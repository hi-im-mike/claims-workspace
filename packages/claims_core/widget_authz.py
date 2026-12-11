"""Widget correlation IDs (plan section 6.6).

The widget holds no tokens. Each rendered widget instance gets a correlation ID bound to
{run_id, claim_id, card_sha, audience, user or conversation, actions, expires_at}. Every widget
`tools/call` is checked here before anything runs: the ID must exist, be live, match the run and audience,
belong to the caller, and list the action. Claim access is re-checked live, so a reassignment or an expired
grant takes effect on the next call even if the widget is still open.

The UI milestone resolves `widget.actions` per audience from the card and calls `issue` / `check` from the
card routes; this module owns only the policy and storage.
"""
from __future__ import annotations

import secrets
from typing import Any

from sqlalchemy.engine import Connection

from .authz import Forbidden, require_claim_access
from .config import get_settings
from .db import as_json, execute, fetch_one
from .models import Claim
from .ports import Principal

AUDIENCES = ("workbench", "teams")
# Write-like actions need a verified workbench user. Teams is read-only in v1 (plan 6.7).
WORKBENCH_ONLY_ACTIONS = frozenset({
    "review.approve_note", "review.confirm_fact", "review.edit_draft", "intake.confirm_match",
})


def issue(conn: Connection, *, run_id: str, claim: Claim, card_sha: str, audience: str, actions: list[str],
          principal: Principal | None = None, conversation_id: str | None = None,
          ttl_seconds: int | None = None) -> dict[str, Any]:
    if audience not in AUDIENCES:
        raise Forbidden(f"unknown audience {audience}")
    if audience == "workbench":
        if principal is None:
            raise Forbidden("workbench widgets need a signed-in user")
        require_claim_access(conn, principal, claim)
        subject = principal.subject
    else:
        if not conversation_id:
            raise Forbidden("teams widgets need a conversation id")
        subject = None
        actions = [a for a in actions if a not in WORKBENCH_ONLY_ACTIONS]
    correlation_id = f"wc_{secrets.token_urlsafe(24)}"
    ttl = ttl_seconds or get_settings().widget_correlation_ttl_seconds
    row = fetch_one(conn, """
        insert into widget_correlations
            (correlation_id, run_id, claim_id, card_sha, audience, subject, conversation_id, actions, expires_at)
        values (:id, :run, :claim, :sha, :aud, :sub, :conv, cast(:actions as jsonb), now() + make_interval(secs => :ttl))
        returning expires_at
    """, id=correlation_id, run=run_id, claim=claim.claim_id, sha=card_sha, aud=audience, sub=subject,
        conv=conversation_id, actions=as_json(sorted(set(actions))), ttl=ttl)
    return {"correlation_id": correlation_id, "run_id": run_id, "claim_id": claim.claim_id, "card_sha": card_sha,
            "audience": audience, "actions": sorted(set(actions)), "expires_at": row["expires_at"].isoformat()}


def check(conn: Connection, *, correlation_id: str, run_id: str, action: str, audience: str,
          principal: Principal | None = None, conversation_id: str | None = None,
          claim: Claim | None = None) -> dict[str, Any]:
    """Authorize one widget action. Returns the stored binding; raises Forbidden with a generic reason."""
    row = fetch_one(conn, """select *, expires_at <= now() as expired from widget_correlations
                             where correlation_id = :id""", id=correlation_id)
    if row is None:
        raise Forbidden("unknown correlation id")
    if row["revoked_at"] is not None or row["expired"]:
        raise Forbidden("correlation id expired")
    if row["run_id"] != run_id or row["audience"] != audience:
        raise Forbidden("correlation id does not match this run")
    if action not in row["actions"]:
        raise Forbidden(f"action {action} not allowed for this widget")
    if action in WORKBENCH_ONLY_ACTIONS and audience != "workbench":
        raise Forbidden(f"{action} is only accepted from the workbench")
    if audience == "workbench":
        if principal is None or principal.subject != row["subject"]:
            raise Forbidden("correlation id belongs to another user")
        if claim is None:
            from claims_adapters import factory
            claim = factory.legacy().get_claim(row["claim_id"])
        if claim.claim_id != row["claim_id"]:
            raise Forbidden("correlation id does not match this claim")
        require_claim_access(conn, principal, claim)
    elif conversation_id is None or conversation_id != row["conversation_id"]:
        raise Forbidden("correlation id belongs to another conversation")
    return {k: row[k] for k in ("correlation_id", "run_id", "claim_id", "card_sha", "audience", "actions")}


def revoke_run(conn: Connection, run_id: str) -> int:
    return execute(conn, "update widget_correlations set revoked_at = now() where run_id = :r and revoked_at is null",
                   r=run_id)
