"""Request dependencies shared by every API route.

Placeholder for the identity milestone's module of the same name (same signatures). Until that
lands, nobody is signed in: `current_principal` always answers 401 and `optional_principal` None.
"""
from __future__ import annotations

from fastapi import HTTPException, Request

from claims_core.ports import Principal

SESSION_COOKIE = "cw_session"


def current_principal(request: Request) -> Principal:
    raise HTTPException(401, "not signed in", headers={"WWW-Authenticate": "Bearer"})


def optional_principal(request: Request) -> Principal | None:
    return None
