"""Sign-in: dev personas (IDENTITY_PROVIDER=dev) or Entra OIDC code flow (IDENTITY_PROVIDER=entra).

Both end with the same session cookie (`cw_session`, HttpOnly, SameSite=Lax). API clients may send the
same token as `Authorization: Bearer`.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel

from claims_adapters import factory
from claims_core.authz import Role, active_grants
from claims_core.config import get_settings
from claims_core.db import engine
from claims_core.ports import Principal

from ..deps import SESSION_COOKIE, current_principal

router = APIRouter(prefix="/api/auth", tags=["auth"])
FLOW_COOKIE = "cw_entra_flow"

CAPABILITIES = {
    Role.ADJUSTER: ["claims.read.assigned", "review.approve"],
    Role.SUPERVISOR: ["claims.read.team", "claims.reassign", "access.grant"],
    Role.DEPARTMENT_HEAD: ["analytics.read", "access.drilldown"],
    Role.COMPLIANCE: ["claims.read.all", "rules.replay"],
    Role.PLATFORM: ["ops.read"],
}


def _set_session(response, token: str) -> None:
    s = get_settings()
    response.set_cookie(SESSION_COOKIE, token, max_age=s.session_ttl_minutes * 60, httponly=True,
                        secure=s.session_cookie_secure, samesite="lax", path="/")


@router.get("/providers")
def providers() -> dict:
    idp = factory.identity()
    body: dict = {"provider": idp.provider}
    if idp.provider == "dev":
        body["personas"] = idp.personas()
    return body


class DevLogin(BaseModel):
    subject: str


@router.post("/dev/login")
def dev_login(body: DevLogin) -> JSONResponse:
    idp = factory.identity()
    if idp.provider != "dev":
        raise HTTPException(404)
    try:
        token = idp.login(body.subject)
    except KeyError as exc:
        raise HTTPException(400, "unknown persona") from exc
    response = JSONResponse({"principal": idp.authenticate(token).model_dump(), "token": token})
    _set_session(response, token)
    return response


@router.get("/entra/login")
def entra_login() -> RedirectResponse:
    idp = factory.identity()
    if idp.provider != "entra":
        raise HTTPException(404)
    url, flow = idp.begin()
    response = RedirectResponse(url, status_code=302)
    response.set_cookie(FLOW_COOKIE, flow, max_age=600, httponly=True, secure=get_settings().session_cookie_secure,
                        samesite="lax", path="/api/auth/entra")
    return response


@router.get("/entra/callback")
def entra_callback(request: Request, code: str = "", state: str = "", error: str = "") -> RedirectResponse:
    idp = factory.identity()
    if idp.provider != "entra":
        raise HTTPException(404)
    from claims_adapters.identity.entra import EntraLoginError

    if error or not code:
        raise HTTPException(401, "sign-in was cancelled or failed")
    try:
        principal = idp.complete(code=code, state=state, flow_cookie=request.cookies.get(FLOW_COOKIE, ""))
    except EntraLoginError as exc:
        raise HTTPException(401, str(exc)) from exc
    response = RedirectResponse("/", status_code=302)
    response.delete_cookie(FLOW_COOKIE, path="/api/auth/entra")
    _set_session(response, idp.login(principal))
    return response


@router.get("/me")
def me(principal: Principal = Depends(current_principal)) -> dict:
    with engine().connect() as conn:
        grants = active_grants(conn, principal)
    return {"principal": principal.model_dump(), "capabilities": CAPABILITIES.get(principal.role, []),
            "grants": grants}


@router.post("/logout")
def logout() -> JSONResponse:
    response = JSONResponse({"signed_out": True})
    response.delete_cookie(SESSION_COOKIE, path="/")
    return response
