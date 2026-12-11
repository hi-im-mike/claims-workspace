"""Per-step run tokens for agent tool calls.

The orchestrator mints one per step. The tool gateway binds claim_id and tenant_id from the token, never
from model arguments, and allows only the listed tools. Tokens are short-lived and carry no claim data.
"""
from __future__ import annotations

import time
import uuid

import jwt
from pydantic import BaseModel

from .config import get_settings

AUDIENCE = "claims-tools"


class RunToken(BaseModel):
    tenant_id: str
    claim_id: str
    client_id: str
    run_id: str
    step_id: str
    allowed_tools: list[str]
    acting_identity: str
    exp: int
    jti: str


class InvalidRunToken(Exception):
    pass


def mint(*, claim_id: str, client_id: str, run_id: str, step_id: str, allowed_tools: list[str],
         acting_identity: str = "svc:workflow", ttl: int | None = None) -> str:
    s = get_settings()
    claims = RunToken(tenant_id=s.tenant_id, claim_id=claim_id, client_id=client_id, run_id=run_id, step_id=step_id,
                      allowed_tools=allowed_tools, acting_identity=acting_identity,
                      exp=int(time.time()) + (ttl or s.run_token_ttl_seconds), jti=uuid.uuid4().hex)
    return jwt.encode({**claims.model_dump(), "aud": AUDIENCE}, s.run_token_secret, algorithm="HS256")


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
