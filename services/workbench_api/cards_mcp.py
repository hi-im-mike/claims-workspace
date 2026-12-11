"""`cards` MCP server (SSE transport), mounted at /mcp/cards: card widgets as MCP App resources (plan 6.4).

Widgets are exposed as `ui://claims/cards/<card_id>` with MIME `text/html;profile=mcp-app`, which is how
Teams and other MCP Apps hosts discover them later. The installed MCP SDK has no `_meta` on resources yet,
so `describe_card` returns what `_meta.ui` will carry: the CSP, the four security-policy lists, display
modes and the actions each audience may call. Templates hold no claim data; views and actions stay on the
authorized card API (`/api/cards/...`).

Clients connect to GET /mcp/cards/sse with `Authorization: Bearer <workbench session>`.
"""
from __future__ import annotations

import contextvars
import json

from mcp.server.fastmcp import FastMCP
from mcp.server.sse import SseServerTransport
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Mount, Route

from claims_adapters import factory
from claims_adapters.identity.session import InvalidSession
from claims_core import cards
from claims_core.ports import Principal

MIME = "text/html;profile=mcp-app"
current_principal: contextvars.ContextVar[Principal | None] = contextvars.ContextVar("cards_principal", default=None)
server = FastMCP("claims-cards")


def _resolve(card_id: str, state: str | None = None) -> cards.ResolvedCard:
    if current_principal.get() is None:
        raise PermissionError("no workbench session bound to this MCP session")
    product_line, _, workflow = card_id.partition(".")
    return cards.resolve(product_line, workflow or None, {"state": state} if state else None)


@server.resource("ui://claims/cards/{card_id}", name="card widget", mime_type=MIME,
                 description="Single-file card widget template (no claim data); render it with a card view model.")
def card_widget(card_id: str) -> str:
    return cards.widget_html(_resolve(card_id))


@server.tool(name="describe_card", description="What a host needs to sandbox and drive a card widget: resource URI, "
             "widget_sha, CSP and security policy, display modes, and the actions each audience may call.")
def describe_card(card_id: str, state: str | None = None, audience: str = "workbench") -> str:
    resolved = _resolve(card_id, state)
    return json.dumps({**cards.describe(resolved, audience), "mime_type": MIME}, default=str)


sse = SseServerTransport("/mcp/cards/messages/")


async def handle_sse(request: Request):
    auth = request.headers.get("authorization", "")
    try:
        principal = factory.identity().authenticate(auth.removeprefix("Bearer ").strip())
    except InvalidSession:
        return JSONResponse({"error": "invalid session"}, status_code=401)
    current_principal.set(principal)
    async with sse.connect_sse(request.scope, request.receive, request._send) as (read, write):
        await server._mcp_server.run(read, write, server._mcp_server.create_initialization_options())


app = Starlette(routes=[Route("/sse", endpoint=handle_sse), Mount("/messages/", app=sse.handle_post_message)])
