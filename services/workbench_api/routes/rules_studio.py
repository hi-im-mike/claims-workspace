"""Rules studio API: AI drafts, change-set review, two-person publish and rollback.

Drafting and submitting need the platform (rules engineer) or compliance role. The rules service
enforces the two-person rule itself from a signed assertion naming the signed-in user, so this API
can't publish on its own. No route here reads claim data.
"""
from __future__ import annotations

from datetime import date
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel

from claims_core.authz import Forbidden, Role, require_role
from claims_core.ports import Principal
from claims_core.rules_authoring import client, drafts, tokens
from claims_core.rules_authoring.assistant import AuthoringRequest, draft
from claims_core.rules_authoring.client import RulesServiceError
from claims_core.rules_authoring.tools import AGENT_TOOLS

from ..deps import current_principal

router = APIRouter(prefix="/api/rules-studio", tags=["rules studio"])
STUDIO_ROLES = (Role.PLATFORM, Role.COMPLIANCE)


def studio_user(principal: Principal = Depends(current_principal)) -> Principal:
    try:
        require_role(principal, *STUDIO_ROLES)
    except Forbidden as exc:
        raise HTTPException(403, "the rules studio needs the platform or compliance role") from exc
    return principal


def _rules(fn, *args):
    try:
        return fn(*args)
    except RulesServiceError as exc:
        raise HTTPException(exc.status, exc.detail) from exc


def _draft(draft_id: str) -> dict[str, Any]:
    found = drafts.get(draft_id)
    if not found:
        raise HTTPException(404, "no such draft")
    return found


@router.post("/drafts")
def create_draft(body: AuthoringRequest, principal: Principal = Depends(studio_user)) -> dict[str, Any]:
    try:
        return draft(body, principal)
    except Forbidden as exc:
        raise HTTPException(400, str(exc)) from exc
    except RulesServiceError as exc:
        raise HTTPException(502 if exc.status >= 500 else exc.status, exc.detail) from exc


@router.get("/drafts")
def list_drafts(product_line: str | None = None, _: Principal = Depends(studio_user)) -> list[dict[str, Any]]:
    return drafts.list_drafts(product_line)


@router.get("/drafts/{draft_id}")
def get_draft(draft_id: str, _: Principal = Depends(studio_user)) -> dict[str, Any]:
    return _draft(draft_id)


@router.get("/drafts/{draft_id}/patch", response_class=PlainTextResponse)
def get_patch(draft_id: str, _: Principal = Depends(studio_user)) -> PlainTextResponse:
    return PlainTextResponse(_draft(draft_id)["patch"], media_type="text/x-patch")


@router.post("/drafts/{draft_id}/submit")
def submit_draft(draft_id: str, principal: Principal = Depends(studio_user)) -> dict[str, Any]:
    found = _draft(draft_id)
    if found["requested_by"].get("subject") != principal.subject:
        raise HTTPException(403, "only the person who requested the draft can submit it as its author")
    if found["status"] == "submitted":
        raise HTTPException(409, {"error": "already_submitted", "changeset_id": found.get("changeset_id")})
    if not found["files"]:
        raise HTTPException(409, "this draft has no file changes to submit")
    body = {k: found[k] for k in ("product_line", "title", "files", "acknowledged_overrides", "changelog",
                                  "citations", "gaps", "ai", "draft_id")} | {"source": "ai_draft"}
    changeset = _rules(client.submit, body, principal)
    drafts.mark_submitted(draft_id, changeset["changeset_id"])
    return changeset


@router.get("/changesets")
def list_changesets(product_line: str | None = None, _: Principal = Depends(studio_user)) -> list[dict[str, Any]]:
    return _rules(client.list_changesets, product_line)


@router.get("/changesets/{changeset_id}")
def get_changeset(changeset_id: str, _: Principal = Depends(studio_user)) -> dict[str, Any]:
    return _rules(client.get_changeset, changeset_id)


class Review(BaseModel):
    decision: Literal["approve", "reject"] = "approve"
    comment: str = ""
    changeset_sha256: str


@router.post("/changesets/{changeset_id}/review")
def review(changeset_id: str, body: Review, principal: Principal = Depends(studio_user)) -> dict[str, Any]:
    """`changeset_sha256` is the content hash the reviewer looked at; a changed change set can't be approved."""
    return _rules(client.review, {"changeset_id": changeset_id, "sha256": body.changeset_sha256}, principal,
                  body.decision, body.comment)


class Publish(BaseModel):
    changeset_sha256: str


@router.post("/changesets/{changeset_id}/publish")
def publish(changeset_id: str, body: Publish, principal: Principal = Depends(studio_user)) -> dict[str, Any]:
    return _rules(client.publish, {"changeset_id": changeset_id, "sha256": body.changeset_sha256}, principal)


class Rollback(BaseModel):
    product_line: str
    to_version: str
    pack_version: str
    effective_from: date


@router.post("/rollback")
def rollback(body: Rollback, principal: Principal = Depends(studio_user)) -> dict[str, Any]:
    return _rules(client.rollback, body.product_line, {"to_version": body.to_version, "pack_version": body.pack_version,
                                                       "effective_from": body.effective_from.isoformat()}, principal)


@router.post("/mcp-token")
def mcp_token(principal: Principal = Depends(studio_user)) -> dict[str, Any]:
    """A rules-authoring scope token for an external MCP client (for example an IDE agent) at /mcp/rules-authoring."""
    return {"token": tokens.mint(subject=principal.subject, allowed_tools=AGENT_TOOLS), "tools": AGENT_TOOLS,
            "sse": "/mcp/rules-authoring/sse"}
