"""JSON form of the agent tools for in-process callers and tests. Same run-token rules as /mcp."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Header, HTTPException

from claims_core import tools
from claims_core.authz import Forbidden
from claims_core.run_tokens import InvalidRunToken, verify

router = APIRouter(prefix="/api/tools", tags=["agent tools"])


@router.get("")
def list_tools() -> list[dict[str, str]]:
    return [{"name": name, "group": group, "description": desc} for name, (group, desc, _) in tools.TOOLS.items()]


@router.post("/{name}")
def call_tool(name: str, args: dict[str, Any] | None = None, authorization: str = Header("")) -> Any:
    try:
        token = verify(authorization.removeprefix("Bearer ").strip())
    except InvalidRunToken as exc:
        raise HTTPException(401, "invalid run token") from exc
    try:
        return tools.call(name, token, args or {})
    except InvalidRunToken as exc:
        raise HTTPException(401, str(exc)) from exc
    except Forbidden as exc:
        raise HTTPException(403, str(exc)) from exc
