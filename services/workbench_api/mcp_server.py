"""MCP server for agent tools (SSE transport), mounted at /mcp.

Clients connect to GET /mcp/sse with `Authorization: Bearer <run token>`. The token is verified once per
session and bound to it; every tools/call is checked against the token's allowlist and claim.
"""
from __future__ import annotations

import contextvars
import json
from typing import Any

from mcp.server.fastmcp import FastMCP
from mcp.server.sse import SseServerTransport
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Mount, Route

from claims_core import tools
from claims_core.run_tokens import InvalidRunToken, RunToken, verify

current_token: contextvars.ContextVar[RunToken | None] = contextvars.ContextVar("current_token", default=None)
server = FastMCP("claims-workbench-tools")


def _call(name: str, args: dict[str, Any]) -> str:
    token = current_token.get()
    if token is None:
        raise PermissionError("no run token bound to this session")
    return json.dumps(tools.call(name, token, args), default=str)


@server.tool(name="get_claim", description=tools.TOOLS["get_claim"][1])
def get_claim() -> str:
    return _call("get_claim", {})


@server.tool(name="list_documents", description=tools.TOOLS["list_documents"][1])
def list_documents() -> str:
    return _call("list_documents", {})


@server.tool(name="search_claim_evidence", description=tools.TOOLS["search_claim_evidence"][1])
def search_claim_evidence(query: str, k: int = 5) -> str:
    return _call("search_claim_evidence", {"query": query, "k": k})


@server.tool(name="get_obligations", description=tools.TOOLS["get_obligations"][1])
def get_obligations() -> str:
    return _call("get_obligations", {})


sse = SseServerTransport("/mcp/messages/")


async def handle_sse(request: Request):
    auth = request.headers.get("authorization", "")
    try:
        token = verify(auth.removeprefix("Bearer ").strip())
    except InvalidRunToken:
        return JSONResponse({"error": "invalid run token"}, status_code=401)
    current_token.set(token)
    async with sse.connect_sse(request.scope, request.receive, request._send) as (read, write):
        await server._mcp_server.run(read, write, server._mcp_server.create_initialization_options())


app = Starlette(routes=[Route("/sse", endpoint=handle_sse), Mount("/messages/", app=sse.handle_post_message)])
