"""MCP server for the `rules-authoring` scope (SSE transport), mounted at /mcp/rules-authoring.

Clients connect to GET /mcp/rules-authoring/sse with `Authorization: Bearer <authoring token>` (from
POST /api/rules-studio/mcp-token). Claim-scoped run tokens are refused here, and authoring tokens are
refused by the claim tools at /mcp. There is no claim tool and no publish tool in this scope.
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

from claims_core.rules_authoring import tools
from claims_core.rules_authoring.tokens import AuthoringToken, InvalidAuthoringToken, verify

current_token: contextvars.ContextVar[AuthoringToken | None] = contextvars.ContextVar("authoring_token", default=None)
server = FastMCP("claims-rules-authoring")


def _call(name: str, args: dict[str, Any]) -> str:
    token = current_token.get()
    if token is None:
        raise PermissionError("no authoring token bound to this session")
    return json.dumps(tools.call(name, token, args), default=str)


@server.tool(name="list_rule_packs", description=tools.TOOLS["list_rule_packs"][0])
def list_rule_packs() -> str:
    return _call("list_rule_packs", {})


@server.tool(name="get_rule_pack", description=tools.TOOLS["get_rule_pack"][0])
def get_rule_pack(product_line: str, version: str | None = None) -> str:
    return _call("get_rule_pack", {"product_line": product_line, "version": version})


@server.tool(name="get_mapper", description=tools.TOOLS["get_mapper"][0])
def get_mapper(product_line: str) -> str:
    return _call("get_mapper", {"product_line": product_line})


@server.tool(name="list_fixtures", description=tools.TOOLS["list_fixtures"][0])
def list_fixtures(product_line: str) -> str:
    return _call("list_fixtures", {"product_line": product_line})


@server.tool(name="fetch_source", description=tools.TOOLS["fetch_source"][0])
def fetch_source(url: str) -> str:
    return _call("fetch_source", {"url": url})


@server.tool(name="sandbox_evaluate", description=tools.TOOLS["sandbox_evaluate"][0])
def sandbox_evaluate(pack: dict, request: dict) -> str:
    return _call("sandbox_evaluate", {"pack": pack, "request": request})


@server.tool(name="run_gate", description=tools.TOOLS["run_gate"][0])
def run_gate(product_line: str, files: dict[str, str], acknowledged_overrides: list[str] | None = None) -> str:
    return _call("run_gate", {"product_line": product_line, "files": files,
                              "acknowledged_overrides": acknowledged_overrides or []})


@server.tool(name="write_draft", description=tools.TOOLS["write_draft"][0])
def write_draft(draft: dict) -> str:
    return _call("write_draft", {"draft": draft})


sse = SseServerTransport("/mcp/rules-authoring/messages/")


async def handle_sse(request: Request):
    auth = request.headers.get("authorization", "")
    try:
        token = verify(auth.removeprefix("Bearer ").strip())
    except InvalidAuthoringToken:
        return JSONResponse({"error": "invalid authoring token"}, status_code=401)
    current_token.set(token)
    async with sse.connect_sse(request.scope, request.receive, request._send) as (read, write):
        await server._mcp_server.run(read, write, server._mcp_server.create_initialization_options())


app = Starlette(routes=[Route("/sse", endpoint=handle_sse), Mount("/messages/", app=sse.handle_post_message)])
