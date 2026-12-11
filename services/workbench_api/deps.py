"""Request dependencies shared by every API route.

Contract for other routes: `principal: Principal = Depends(current_principal)`. It returns the signed-in
user resolved from the session (cookie `cw_session` or `Authorization: Bearer <session>`) and raises 401
otherwise. Authorization against claims stays in `claims_core.authz`; this only answers "who".

Stand-in with the same signatures and session format as the identity milestone's version, which replaces
this file when it merges.
"""
from __future__ import annotations

import jwt
from fastapi import HTTPException, Request

from claims_core.config import get_settings
from claims_core.ports import Principal

SESSION_COOKIE = "cw_session"
AUDIENCE = "claims-workbench"
ISSUER = "claims-workbench-api"


def session_token(request: Request) -> str:
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return request.cookies.get(SESSION_COOKIE, "")


def _decode(token: str) -> Principal:
    data = jwt.decode(token, get_settings().dev_jwt_secret, algorithms=["HS256"], audience=AUDIENCE, issuer=ISSUER)
    return Principal.model_validate(data)


def current_principal(request: Request) -> Principal:
    try:
        return _decode(session_token(request))
    except (jwt.PyJWTError, ValueError) as exc:
        raise HTTPException(401, "not signed in", headers={"WWW-Authenticate": "Bearer"}) from exc


def optional_principal(request: Request) -> Principal | None:
    try:
        return _decode(session_token(request))
    except (jwt.PyJWTError, ValueError):
        return None
