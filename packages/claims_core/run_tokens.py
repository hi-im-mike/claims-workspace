"""Per-step run tokens for agent tool calls.

The orchestrator mints one per step. The tool gateway binds claim_id and tenant_id from the token, never
from model arguments, and allows only the listed tools. Tokens are short-lived and carry no claim data.

`mint_for_step` is the path the orchestrator uses: the allowlist is clamped to the card workflow's tool
ceiling, and a user-acting token is only minted if that user can access the claim. `require_active` runs on
every tool call (MCP sessions outlive a single request), so expiry and revocation take effect mid-session.
"""
from __future__ import annotations

import time
import uuid

import jwt
from pydantic import BaseModel
from sqlalchemy.engine import Connection

from .config import get_settings
from .db import execute, fetch_one

AUDIENCE = "claims-tools"
SERVICE_PREFIX = "svc:"


class RunToken(BaseModel):
    tenant_id: str
    claim_id: str
    client_id: str
    run_id: str
    step_id: str
    allowed_tools: list[str]
    acting_identity: str
    exp: int
    iat: int = 0
    jti: str

    @property
    def user_acting(self) -> bool:
        return not self.acting_identity.startswith(SERVICE_PREFIX)


class InvalidRunToken(Exception):
    pass


def mint(*, claim_id: str, client_id: str, run_id: str, step_id: str, allowed_tools: list[str],
         acting_identity: str = "svc:workflow", ttl: int | None = None) -> str:
    s = get_settings()
    now = int(time.time())
    claims = RunToken(tenant_id=s.tenant_id, claim_id=claim_id, client_id=client_id, run_id=run_id, step_id=step_id,
                      allowed_tools=allowed_tools, acting_identity=acting_identity,
                      exp=now + (ttl or s.run_token_ttl_seconds), iat=now, jti=uuid.uuid4().hex)
    return jwt.encode({**claims.model_dump(), "aud": AUDIENCE}, s.run_token_secret, algorithm="HS256")


def mint_for_step(conn: Connection, *, claim, run_id: str, step_id: str, tools: list[str],
                  workflow_id: str | None = None, acting=None, ttl: int | None = None) -> str:
    """Mint a token whose tools never exceed the card workflow's ceiling.

    `claim` is a `models.Claim`; `acting` is the user `Principal` the step acts for, or None for the
    background service identity.
    """
    from .authz import require_claim_access
    from .cards import get_workflow

    ceiling = set(get_workflow(claim.product_line, workflow_id).tools)
    allowed = [t for t in tools if t in ceiling]
    acting_identity = "svc:workflow"
    if acting is not None:
        require_claim_access(conn, acting, claim)
        if acting.subject.startswith(SERVICE_PREFIX):
            raise InvalidRunToken("user-acting tokens need a user principal")
        acting_identity = acting.subject
    return mint(claim_id=claim.claim_id, client_id=claim.client_id, run_id=run_id, step_id=step_id,
                allowed_tools=allowed, acting_identity=acting_identity, ttl=ttl)


def verify(token: str) -> RunToken:
    try:
        data = jwt.decode(token, get_settings().run_token_secret, algorithms=["HS256"], audience=AUDIENCE)
    except jwt.PyJWTError as exc:
        raise InvalidRunToken(type(exc).__name__) from exc
    data.pop("aud", None)
    token_claims = RunToken.model_validate(data)
    if token_claims.tenant_id != get_settings().tenant_id:
        raise InvalidRunToken("tenant mismatch")
    return token_claims


def require_active(conn: Connection, token: RunToken) -> None:
    if token.exp <= time.time():
        raise InvalidRunToken("expired")
    revoked = fetch_one(conn, """
        select reason from run_token_revocations
        where run_id = :run or jti = :jti
           or (claim_id = :claim and (not user_acting_only or :user) and revoked_at >= to_timestamp(:iat))
        limit 1
    """, run=token.run_id, jti=token.jti, claim=token.claim_id, user=token.user_acting, iat=token.iat)
    if revoked:
        raise InvalidRunToken(f"revoked: {revoked['reason']}")


def revoke_run(conn: Connection, run_id: str, reason: str) -> None:
    execute(conn, "insert into run_token_revocations (run_id, reason) values (:r, :why)", r=run_id, why=reason)


def revoke_token(conn: Connection, jti: str, reason: str) -> None:
    execute(conn, "insert into run_token_revocations (jti, reason) values (:j, :why)", j=jti, why=reason)
