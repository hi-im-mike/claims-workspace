"""Workbench session tokens: a short HS256 JWT that carries the resolved Principal.

Both identity providers end at the same place: after dev persona selection or the Entra code flow, the API
issues one of these and every request is authorized from it. The token never carries claim data.
"""
from __future__ import annotations

import time
import uuid

import jwt

from claims_core.ports import Principal

AUDIENCE = "claims-workbench"
ISSUER = "claims-workbench-api"


class InvalidSession(Exception):
    pass


def issue(principal: Principal, *, secret: str, ttl_minutes: int, idp: str) -> str:
    now = int(time.time())
    payload = {**principal.model_dump(), "sub": principal.subject, "idp": idp, "iat": now,
               "exp": now + ttl_minutes * 60, "jti": uuid.uuid4().hex, "aud": AUDIENCE, "iss": ISSUER}
    return jwt.encode(payload, secret, algorithm="HS256")


def decode(token: str, *, secret: str, idp: str | None = None) -> Principal:
    if not token:
        raise InvalidSession("missing")
    try:
        data = jwt.decode(token, secret, algorithms=["HS256"], audience=AUDIENCE, issuer=ISSUER)
    except jwt.PyJWTError as exc:
        raise InvalidSession(type(exc).__name__) from exc
    if idp is not None and data.get("idp") != idp:
        raise InvalidSession("issued by a different identity provider")
    return Principal.model_validate(data)
