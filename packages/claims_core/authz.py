"""Server-side authorization.

Every claim read, search, tool call and write passes through `require_claim_access`. Scope is
client + product line + jurisdiction first, then role: adjusters see claims they currently own
(workbench reassignment overlay first, then the legacy adjuster), supervisors see their team,
department heads see aggregates only unless they hold a time-boxed drill-down grant, compliance reads
everything in its clients, platform sees no claim data. Callers add checks; policy lives here.
"""
from __future__ import annotations

import uuid
from enum import StrEnum

from sqlalchemy.engine import Connection

from .config import get_settings
from .db import audit, execute, fetch_all, fetch_one
from .events import CLAIM_ACCESS_GRANTED, CLAIM_REASSIGNED
from .models import Claim
from .outbox import emit_new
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
        """select 1 from access_grants
           where principal = :p and claim_id = :c and expires_at > now() and revoked_at is null""",
        p=principal.subject, c=claim_id,
    ))


def in_scope(principal: Principal, claim: Claim) -> bool:
    """Client, product line and jurisdiction ceilings. Necessary for every role, never sufficient."""
    if "*" not in principal.client_ids and claim.client_id not in principal.client_ids:
        return False
    if principal.product_lines and claim.product_line not in principal.product_lines:
        return False
    if principal.jurisdictions and claim.jurisdiction.state not in principal.jurisdictions:
        return False
    return True


def access_reason(conn: Connection, principal: Principal, claim: Claim) -> str | None:
    """Why the principal may read this claim ("assigned", "team", "grant", "compliance", "service"), or None."""
    if not in_scope(principal, claim):
        return None
    role = principal.role
    if role == Role.ADJUSTER:
        return "assigned" if current_owner(conn, claim) == principal.name else None
    if role == Role.SUPERVISOR:
        return "team" if principal.team is not None and claim.team == principal.team else None
    if role == Role.DEPARTMENT_HEAD:
        return "grant" if has_grant(conn, principal, claim.claim_id) else None
    if role == Role.COMPLIANCE:
        return "compliance"
    if role == Role.SERVICE:
        return "service" if "*" in principal.grants or claim.claim_id in principal.grants else None
    return None


def can_access_claim(conn: Connection, principal: Principal, claim: Claim) -> bool:
    return access_reason(conn, principal, claim) is not None


def require_claim_access(conn: Connection, principal: Principal, claim: Claim) -> str:
    reason = access_reason(conn, principal, claim)
    if reason is None:
        raise Forbidden(f"{principal.subject} may not access {claim.claim_id}")
    return reason


def visible_claims(conn: Connection, principal: Principal, claims: list[Claim]) -> list[tuple[Claim, str]]:
    """Filter a candidate list (the queue) down to what the principal may see, with the reason."""
    out = []
    for claim in claims:
        reason = access_reason(conn, principal, claim)
        if reason is not None:
            out.append((claim, reason))
    return out


def require_role(principal: Principal, *roles: str) -> None:
    if principal.role not in roles:
        raise Forbidden(f"role {principal.role} not permitted")


def can_approve(conn: Connection, principal: Principal, claim: Claim) -> bool:
    """Only the adjuster who currently owns the claim approves notes for it."""
    return principal.role == Role.ADJUSTER and access_reason(conn, principal, claim) == "assigned"


def can_reassign(principal: Principal, claim: Claim) -> bool:
    return (principal.role == Role.SUPERVISOR and in_scope(principal, claim)
            and principal.team is not None and claim.team == principal.team)


def revoke_user_delegations(conn: Connection, claim_id: str, reason: str) -> None:
    """Invalidate user-acting run tokens and workbench widget instances for a claim (ownership changed)."""
    execute(conn, """insert into run_token_revocations (claim_id, user_acting_only, reason)
                     values (:c, true, :r)""", c=claim_id, r=reason)
    execute(conn, """update widget_correlations set revoked_at = now()
                     where claim_id = :c and audience = 'workbench' and revoked_at is null""", c=claim_id)


def reassign(conn: Connection, principal: Principal, claim: Claim, to_adjuster: str, reason: str) -> dict:
    """Workbench reassignment overlay. Legacy keeps its adjuster; the workbench owner wins for authz."""
    if not can_reassign(principal, claim):
        raise Forbidden(f"{principal.subject} may not reassign {claim.claim_id}")
    previous = current_owner(conn, claim)
    if previous == to_adjuster:
        return {"claim_id": claim.claim_id, "adjuster": to_adjuster, "changed": False}
    execute(conn, """
        insert into assignments (claim_id, adjuster, assigned_by, assigned_at, reason)
        values (:c, :a, :by, now(), :r)
        on conflict (claim_id) do update set adjuster = excluded.adjuster, assigned_by = excluded.assigned_by,
                                             assigned_at = excluded.assigned_at, reason = excluded.reason
    """, c=claim.claim_id, a=to_adjuster, by=principal.subject, r=reason)
    revoke_user_delegations(conn, claim.claim_id, "reassigned")
    audit(conn, actor=principal.subject, action="claim.reassigned", claim_id=claim.claim_id,
          previous=previous, adjuster=to_adjuster, reason=reason)
    emit_new(conn, CLAIM_REASSIGNED, subject_ref=f"claim:{claim.claim_id}", correlation_id=f"reassign-{uuid.uuid4().hex[:12]}",
             claim_id=claim.claim_id, claim_version=claim.claim_version)
    return {"claim_id": claim.claim_id, "adjuster": to_adjuster, "previous": previous, "changed": True}


def grant_access(conn: Connection, granter: Principal, claim: Claim, *, grantee: str | None = None,
                 minutes: int | None = None, reason: str) -> dict:
    """Time-boxed claim access.

    A department head may open a drill-down for themselves with a stated reason (audited). A supervisor may
    grant any principal access to a claim on their team. Grants never widen client scope: the grantee still
    needs the claim's client in their own ceiling.
    """
    s = get_settings()
    if not reason.strip():
        raise Forbidden("a reason is required")
    grantee = grantee or granter.subject
    if granter.role == Role.DEPARTMENT_HEAD and grantee == granter.subject and in_scope(granter, claim):
        minutes = min(minutes or s.drilldown_grant_minutes, s.drilldown_grant_minutes)
        kind = "drilldown"
    elif can_reassign(granter, claim):
        minutes = min(minutes or s.drilldown_grant_minutes, s.max_grant_minutes)
        kind = "supervisor_grant"
    else:
        raise Forbidden(f"{granter.subject} may not grant access to {claim.claim_id}")
    grant_id = f"grant-{uuid.uuid4().hex[:16]}"
    expires_at = fetch_one(conn, """
        insert into access_grants (grant_id, principal, claim_id, granted_by, expires_at, reason)
        values (:g, :p, :c, :by, now() + make_interval(mins => :m), :r) returning expires_at
    """, g=grant_id, p=grantee, c=claim.claim_id, by=granter.subject, m=minutes, r=reason)["expires_at"]
    audit(conn, actor=granter.subject, action=f"access.{kind}", claim_id=claim.claim_id,
          grant_id=grant_id, grantee=grantee, minutes=minutes, reason=reason)
    emit_new(conn, CLAIM_ACCESS_GRANTED, subject_ref=f"claim:{claim.claim_id}", correlation_id=grant_id,
             claim_id=claim.claim_id, kind=kind)
    return {"grant_id": grant_id, "principal": grantee, "claim_id": claim.claim_id, "kind": kind,
            "expires_at": expires_at.isoformat()}


def revoke_grant(conn: Connection, principal: Principal, grant_id: str, claim: Claim) -> None:
    row = fetch_one(conn, "select principal, claim_id from access_grants where grant_id = :g and revoked_at is null",
                    g=grant_id)
    if row is None or row["claim_id"] != claim.claim_id:
        raise Forbidden("unknown grant")
    if row["principal"] != principal.subject and not can_reassign(principal, claim):
        raise Forbidden(f"{principal.subject} may not revoke {grant_id}")
    execute(conn, "update access_grants set revoked_at = now() where grant_id = :g", g=grant_id)
    audit(conn, actor=principal.subject, action="access.revoked", claim_id=claim.claim_id, grant_id=grant_id)


def active_grants(conn: Connection, principal: Principal) -> list[dict]:
    return fetch_all(conn, """select grant_id, claim_id, granted_by, expires_at, reason from access_grants
                              where principal = :p and expires_at > now() and revoked_at is null
                              order by expires_at""", p=principal.subject)


def record_sensitive_read(conn: Connection, principal: Principal, claim: Claim, reason: str) -> None:
    """Drill-down and compliance reads are audited; routine owner and team reads are not."""
    if reason in ("grant", "compliance"):
        audit(conn, actor=principal.subject, action=f"claim.read.{reason}", claim_id=claim.claim_id)


SERVICE_PRINCIPAL = Principal(
    subject="svc:workflow", name="workflow-service", role=Role.SERVICE, client_ids=["*"], grants=["*"],
)


def service_principal_for(claim: Claim) -> Principal:
    """A per-claim service identity for agent reads: one claim, one client, nothing else."""
    return Principal(
        subject=f"svc:agent:{claim.claim_id}", name="agent", role=Role.SERVICE,
        client_ids=[claim.client_id], grants=[claim.claim_id],
    )
