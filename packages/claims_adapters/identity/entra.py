"""Entra ID sign-in: OIDC authorization code flow with PKCE, then a workbench session.

The id_token is validated against the tenant's JWKS (signature, issuer, audience, nonce, tenant). Workbench
scope comes only from ENTRA_ROLE_MAP, keyed by app role value or group object id; a user with no mapped
role is refused. Adjuster assignment matches the legacy adjuster name, so `name` must be the display name
the legacy system uses.
"""
from __future__ import annotations

import base64
import hashlib
import json
import secrets
import time
from typing import Any
from urllib.parse import urlencode

import httpx
import jwt

from claims_core.config import Settings
from claims_core.ports import IdentityPort, Principal

from . import session

FLOW_AUDIENCE = "claims-workbench-entra-flow"
ROLE_PRIORITY = ["compliance", "department_head", "supervisor", "adjuster", "platform"]


class EntraLoginError(Exception):
    pass


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


class EntraIdentity(IdentityPort):
    provider = "entra"

    def __init__(self, settings: Settings, http: httpx.Client | None = None):
        if not (settings.entra_tenant_id and settings.entra_client_id):
            raise ValueError("IDENTITY_PROVIDER=entra needs ENTRA_TENANT_ID and ENTRA_CLIENT_ID")
        if not settings.session_secret:
            raise ValueError("IDENTITY_PROVIDER=entra needs SESSION_SECRET")
        self.settings = settings
        self.http = http or httpx.Client(timeout=10)
        base = f"{settings.entra_authority_host.rstrip('/')}/{settings.entra_tenant_id}"
        self.authorize_endpoint = f"{base}/oauth2/v2.0/authorize"
        self.token_endpoint = f"{base}/oauth2/v2.0/token"
        self.jwks_uri = f"{base}/discovery/v2.0/keys"
        self.issuer = f"{settings.entra_issuer_host.rstrip('/')}/{settings.entra_tenant_id}/v2.0"
        self.role_map: dict[str, dict[str, Any]] = json.loads(settings.entra_role_map or "{}")
        self._jwks: tuple[float, dict[str, Any]] | None = None

    @property
    def secret(self) -> str:
        return self.settings.session_secret

    def begin(self) -> tuple[str, str]:
        """Return (authorize URL, signed flow cookie holding state, nonce and the PKCE verifier)."""
        state, nonce, verifier = secrets.token_urlsafe(24), secrets.token_urlsafe(24), secrets.token_urlsafe(48)
        flow = jwt.encode({"state": state, "nonce": nonce, "verifier": verifier, "aud": FLOW_AUDIENCE,
                           "exp": int(time.time()) + 600}, self.secret, algorithm="HS256")
        query = urlencode({
            "client_id": self.settings.entra_client_id, "response_type": "code",
            "redirect_uri": self.settings.entra_redirect_uri, "response_mode": "query",
            "scope": "openid profile email", "state": state, "nonce": nonce,
            "code_challenge": _b64url(hashlib.sha256(verifier.encode()).digest()), "code_challenge_method": "S256",
        })
        return f"{self.authorize_endpoint}?{query}", flow

    def complete(self, *, code: str, state: str, flow_cookie: str) -> Principal:
        try:
            flow = jwt.decode(flow_cookie, self.secret, algorithms=["HS256"], audience=FLOW_AUDIENCE)
        except jwt.PyJWTError as exc:
            raise EntraLoginError("sign-in flow expired or missing") from exc
        if not secrets.compare_digest(flow["state"], state):
            raise EntraLoginError("state mismatch")
        response = self.http.post(self.token_endpoint, data={
            "client_id": self.settings.entra_client_id, "client_secret": self.settings.entra_client_secret,
            "grant_type": "authorization_code", "code": code, "redirect_uri": self.settings.entra_redirect_uri,
            "code_verifier": flow["verifier"], "scope": "openid profile email",
        })
        if response.status_code != 200:
            raise EntraLoginError(f"token endpoint returned {response.status_code}")
        id_token = response.json().get("id_token")
        if not id_token:
            raise EntraLoginError("no id_token in token response")
        return self.map_claims(self.validate_id_token(id_token, nonce=flow["nonce"]))

    def _signing_key(self, kid: str) -> jwt.PyJWK:
        for force in (False, True):
            if force or self._jwks is None or time.time() - self._jwks[0] > 3600:
                self._jwks = (time.time(), self.http.get(self.jwks_uri).json())
            for key in self._jwks[1].get("keys", []):
                if key.get("kid") == kid:
                    return jwt.PyJWK(key)
        raise EntraLoginError("unknown signing key")

    def validate_id_token(self, id_token: str, *, nonce: str) -> dict[str, Any]:
        try:
            kid = jwt.get_unverified_header(id_token).get("kid", "")
            claims = jwt.decode(id_token, self._signing_key(kid), algorithms=["RS256"],
                                audience=self.settings.entra_client_id, issuer=self.issuer)
        except jwt.PyJWTError as exc:
            raise EntraLoginError(f"invalid id_token: {type(exc).__name__}") from exc
        if not secrets.compare_digest(str(claims.get("nonce", "")), nonce):
            raise EntraLoginError("nonce mismatch")
        if claims.get("tid") != self.settings.entra_tenant_id:
            raise EntraLoginError("wrong tenant")
        return claims

    def map_claims(self, claims: dict[str, Any]) -> Principal:
        keys = [*claims.get("roles", []), *claims.get("groups", [])]
        scopes = [self.role_map[k] for k in keys if k in self.role_map]
        roles = {s["role"] for s in scopes if s.get("role")}
        role = next((r for r in ROLE_PRIORITY if r in roles), None)
        if role is None:
            raise EntraLoginError("no workbench role mapped for this user")

        def union(field: str) -> list[str]:
            return sorted({v for s in scopes for v in s.get(field, [])})

        return Principal(
            subject=claims["oid"], name=claims.get("name") or claims.get("preferred_username", claims["oid"]),
            role=role, client_ids=union("client_ids"), team=next((s["team"] for s in scopes if s.get("team")), None),
            product_lines=union("product_lines"), jurisdictions=union("jurisdictions"),
        )

    def login(self, principal: Principal) -> str:
        return session.issue(principal, secret=self.secret, ttl_minutes=self.settings.session_ttl_minutes,
                             idp=self.provider)

    def authenticate(self, token: str) -> Principal:
        return session.decode(token, secret=self.secret, idp=self.provider)
