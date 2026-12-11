"""HTTP client for the rules service's authoring endpoints, plus the actor assertion it requires.

The assertion format matches services/rules/rules_engine/actors.py: HS256 with RULES_APPROVAL_SECRET,
audience `rules-service`, single-use jti, and for reviews and publish the exact change-set hash.
"""
from __future__ import annotations

import time
import uuid
from typing import Any

import httpx
import jwt

from ..config import get_settings
from ..ports import Principal


class RulesServiceError(Exception):
    def __init__(self, status: int, detail: Any):
        super().__init__(f"rules service HTTP {status}")
        self.status, self.detail = status, detail


def assertion(principal: Principal, action: str, changeset: dict[str, Any] | None = None, ttl: int = 120) -> str:
    now = int(time.time())
    return jwt.encode({
        "sub": principal.subject, "name": principal.name, "role": principal.role, "action": action,
        "changeset_id": changeset and changeset["changeset_id"], "changeset_sha256": changeset and changeset["sha256"],
        "iat": now, "exp": now + ttl, "jti": uuid.uuid4().hex, "aud": "rules-service", "iss": "claims-workbench-api",
    }, get_settings().rules_approval_secret, algorithm="HS256")


def _request(method: str, path: str, *, json: Any = None, params: dict | None = None,
             headers: dict | None = None) -> Any:
    with httpx.Client(base_url=get_settings().rules_base_url, timeout=30) as client:
        response = client.request(method, path, json=json, params=params, headers=headers)
    if response.status_code >= 400:
        try:
            detail = response.json().get("detail", response.text)
        except ValueError:
            detail = response.text
        raise RulesServiceError(response.status_code, detail)
    return response.json()


def list_packs() -> list[dict[str, Any]]:
    return _request("GET", "/packs")


def get_pack(product_line: str, version: str) -> dict[str, Any]:
    return _request("GET", f"/packs/{product_line}/{version}")


def gate(change: dict[str, Any]) -> dict[str, Any]:
    return _request("POST", "/gate", json=change)


def sandbox_evaluate(pack: Any, request: dict[str, Any]) -> dict[str, Any]:
    return _request("POST", "/sandbox/evaluate", json={"pack": pack, "request": request})


def submit(body: dict[str, Any], principal: Principal) -> dict[str, Any]:
    return _request("POST", "/changesets", json=body, headers={"X-Actor-Assertion": assertion(principal, "submit")})


def list_changesets(product_line: str | None = None) -> list[dict[str, Any]]:
    return _request("GET", "/changesets", params={"product_line": product_line} if product_line else None)


def get_changeset(changeset_id: str) -> dict[str, Any]:
    return _request("GET", f"/changesets/{changeset_id}")


def review(changeset: dict[str, Any], principal: Principal, decision: str, comment: str = "") -> dict[str, Any]:
    return _request("POST", f"/changesets/{changeset['changeset_id']}/approvals",
                    json={"decision": decision, "comment": comment},
                    headers={"X-Actor-Assertion": assertion(principal, decision, changeset)})


def publish(changeset: dict[str, Any], principal: Principal) -> dict[str, Any]:
    return _request("POST", "/packs/publish", json={"changeset_id": changeset["changeset_id"]},
                    headers={"X-Actor-Assertion": assertion(principal, "publish", changeset)})


def rollback(product_line: str, body: dict[str, Any], principal: Principal) -> dict[str, Any]:
    return _request("POST", f"/packs/{product_line}/rollback", json=body,
                    headers={"X-Actor-Assertion": assertion(principal, "rollback")})
