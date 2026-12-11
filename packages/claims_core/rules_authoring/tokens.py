"""Tokens for the rules-authoring tool scope.

A different audience from run tokens, so a claim-scoped run token can't open the authoring scope and an
authoring token can't call claim tools. Authoring tokens name the human who asked for the draft, and
carry no claim, client or tenant data beyond the tenant id.
"""
from __future__ import annotations

import time
import uuid

import jwt
from pydantic import BaseModel

from ..config import get_settings

AUDIENCE = "rules-authoring"


class AuthoringToken(BaseModel):
    tenant_id: str
    subject: str
    session_id: str
    allowed_tools: list[str]
    exp: int
    jti: str


class InvalidAuthoringToken(Exception):
    pass


def mint(*, subject: str, allowed_tools: list[str], session_id: str | None = None, ttl: int | None = None) -> str:
    s = get_settings()
    claims = AuthoringToken(tenant_id=s.tenant_id, subject=subject, session_id=session_id or uuid.uuid4().hex[:12],
                            allowed_tools=allowed_tools, exp=int(time.time()) + (ttl or s.rules_authoring_token_ttl_seconds),
                            jti=uuid.uuid4().hex)
    return jwt.encode({**claims.model_dump(), "aud": AUDIENCE}, s.run_token_secret, algorithm="HS256")


def verify(token: str) -> AuthoringToken:
    try:
        data = jwt.decode(token, get_settings().run_token_secret, algorithms=["HS256"], audience=AUDIENCE)
    except jwt.PyJWTError as exc:
        raise InvalidAuthoringToken(type(exc).__name__) from exc
    data.pop("aud", None)
    claims = AuthoringToken.model_validate(data)
    if claims.tenant_id != get_settings().tenant_id:
        raise InvalidAuthoringToken("tenant mismatch")
    return claims
