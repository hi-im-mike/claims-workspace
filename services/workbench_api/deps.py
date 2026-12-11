"""Request dependencies shared by every API route.

Contract for other routes: `principal: Principal = Depends(current_principal)`. It returns the signed-in
user resolved from the session (cookie `cw_session` or `Authorization: Bearer <session>`) and raises 401
otherwise. Authorization against claims stays in `claims_core.authz`; this only answers "who".
"""
from __future__ import annotations

from fastapi import HTTPException, Request

from claims_adapters import factory
from claims_adapters.identity.session import InvalidSession
from claims_core.ports import Principal

SESSION_COOKIE = "cw_session"


def session_token(request: Request) -> str:
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return request.cookies.get(SESSION_COOKIE, "")


def current_principal(request: Request) -> Principal:
    try:
        return factory.identity().authenticate(session_token(request))
    except InvalidSession as exc:
        raise HTTPException(401, "not signed in", headers={"WWW-Authenticate": "Bearer"}) from exc


def optional_principal(request: Request) -> Principal | None:
    try:
        return factory.identity().authenticate(session_token(request))
    except InvalidSession:
        return None
