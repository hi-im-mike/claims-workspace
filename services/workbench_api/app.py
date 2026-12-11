from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from claims_core.authz import Forbidden
from claims_core.logging import configure
from claims_core.ports import LegacyError, LegacyUnavailable

from . import cards_mcp, mcp_server, rules_authoring_mcp
from .routes import access, admin, analytics, auth, cards, claims, events, health, intake, rules_studio, tools

configure("api")
app = FastAPI(title="Claims Workbench API", version="0.1.0")
app.mount("/mcp/rules-authoring", rules_authoring_mcp.app)
app.mount("/mcp/cards", cards_mcp.app)
app.mount("/mcp", mcp_server.app)


@app.exception_handler(Forbidden)
def forbidden(_: Request, exc: Forbidden) -> JSONResponse:
    return JSONResponse({"error": "forbidden"}, status_code=403)


@app.exception_handler(LegacyUnavailable)
def legacy_down(_: Request, exc: LegacyUnavailable) -> JSONResponse:
    return JSONResponse({"error": "legacy_unavailable"}, status_code=503)


@app.exception_handler(LegacyError)
def legacy_error(_: Request, exc: LegacyError) -> JSONResponse:
    return JSONResponse({"error": "legacy_error", "code": str(exc)}, status_code=502)


for module in (health, events, admin, tools, auth, access, claims, analytics, intake, rules_studio, cards):
    app.include_router(module.router)
