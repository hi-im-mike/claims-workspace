"""Who is acting on a change set, as asserted by the workbench API for a signed-in user.

The workbench resolves the user's session and mints a short-lived HS256 assertion (header
`X-Actor-Assertion`) naming the user, their role, the action and, for approvals, the exact change-set
content hash being approved. The rules service trusts nothing else: there is no role header.
Each assertion is single-use (jti).
"""
from __future__ import annotations

import os
import threading
import time

import jwt
from pydantic import BaseModel

AUDIENCE = "rules-service"
ISSUER = "claims-workbench-api"
ACTIONS = {"submit", "approve", "reject", "publish", "rollback"}
_used: dict[str, float] = {}
_lock = threading.Lock()


class InvalidAssertion(Exception):
    pass


class Actor(BaseModel):
    subject: str
    name: str
    role: str
    action: str
    changeset_id: str | None = None
    changeset_sha256: str | None = None


def _secret() -> str:
    return os.environ.get("RULES_APPROVAL_SECRET", "dev-only-rules-approval-secret")


def verify(token: str | None, action: str) -> Actor:
    if not token:
        raise InvalidAssertion("missing X-Actor-Assertion")
    try:
        data = jwt.decode(token, _secret(), algorithms=["HS256"], audience=AUDIENCE, issuer=ISSUER,
                          options={"require": ["exp", "jti", "sub"]})
    except jwt.PyJWTError as exc:
        raise InvalidAssertion(type(exc).__name__) from exc
    if data.get("action") != action or action not in ACTIONS:
        raise InvalidAssertion(f"assertion is for {data.get('action')!r}, not {action!r}")
    now = time.time()
    with _lock:
        for jti, exp in list(_used.items()):
            if exp < now:
                del _used[jti]
        if data["jti"] in _used:
            raise InvalidAssertion("assertion already used")
        _used[data["jti"]] = data["exp"]
    return Actor(subject=data["sub"], name=data.get("name", data["sub"]), role=data.get("role", ""), action=action,
                 changeset_id=data.get("changeset_id"), changeset_sha256=data.get("changeset_sha256"))


def mint(*, subject: str, name: str, role: str, action: str, changeset_id: str | None = None,
         changeset_sha256: str | None = None, ttl: int = 300, secret: str | None = None) -> str:
    """Used by tests and by the workbench (which has its own copy of this format)."""
    import uuid
    now = int(time.time())
    return jwt.encode({"sub": subject, "name": name, "role": role, "action": action, "changeset_id": changeset_id,
                       "changeset_sha256": changeset_sha256, "iat": now, "exp": now + ttl, "jti": uuid.uuid4().hex,
                       "aud": AUDIENCE, "iss": ISSUER}, secret or _secret(), algorithm="HS256")
