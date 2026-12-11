"""Card host API: view model, widget instances, widget tool calls and the live card stream (plan 6.3-6.6).

- `POST /api/cards/{run_id}/instances` issues a widget correlation ID for the signed-in user and returns
  what the card host needs: the widget URL on the dedicated widget origin, display modes and the first view.
- `POST /api/cards/{run_id}/tools/call` is where every widget `tools/call` lands. The correlation ID must
  belong to this user, run and audience and list the action (claims_core.widget_authz); the review functions
  then re-check role, card action and claim access, and approval recomputes draft_sha256 and claim_version.
  Business conflicts come back as MCP results with `isError`, plus the fresh view.
- `GET /api/cards/{run_id}` is the view model; `GET /api/cards/{run_id}/stream` and
  `GET /api/cards/stream?run_id=…` push it over SSE whenever the claim's outbox moves.

A card is opened by run, but always shows the claim's latest run, so a card left open across a new
claim_version shows the new review rather than a superseded one.
"""
from __future__ import annotations

import asyncio
import json
from typing import Any
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from claims_adapters import factory
from claims_adapters.identity.session import InvalidSession
from claims_core import authz, card_view, cards, review, widget_authz, workflow
from claims_core.config import get_settings
from claims_core.db import audit, engine, fetch_all, fetch_one, tx
from claims_core.models import Claim
from claims_core.ports import LegacyError, Principal

from ..deps import current_principal, session_token

router = APIRouter(prefix="/api/cards", tags=["cards"])

WRITE_ACTIONS = {a for a, kind in cards.ACTIONS.items() if kind != "read"}
MAX_STREAM_RUNS = 24
PREVIEW_LIMIT = 6000

CONFLICTS = {
    "facts_unconfirmed": "Confirm the remaining facts before approving.",
    "draft_changed": "The note changed since you opened it. Review the latest version.",
    "claim_version_changed": "The claim was updated since this review was prepared. Review the latest version.",
    "review_not_current": "This draft is no longer current. Review the latest version.",
    "run_not_awaiting_approval": "The review is still updating. Try again in a moment.",
    "escalated": "This review is waiting for a supervisor.",
    "writeback_in_progress": "The note is already being written to the claim.",
    "fact_not_current": "That fact changed. Review the latest version.",
    "fact_not_found": "That fact no longer exists. Review the latest version.",
    "action_id_reused": "That request conflicts with an earlier one. Refresh and try again.",
    "not_an_open_item": "That item is no longer open.",
    "empty_draft": "The note can't be empty.",
    "unknown_decision": "That correction isn't supported.",
}


def _run_and_claim(run_id: str) -> tuple[dict[str, Any], Claim]:
    with engine().connect() as conn:
        run = workflow.get_run(conn, run_id)
    if run is None:
        raise HTTPException(404, "card not found")
    return run, factory.legacy().get_claim(run["claim_id"])


def _view(principal: Principal, claim_id: str, audience: str = "workbench") -> dict[str, Any]:
    claim = factory.legacy().get_claim(claim_id)
    with engine().connect() as conn:
        return card_view.build(conn, principal, claim, None, audience=audience)


def _widget_url(resolved: Any) -> str:
    query = {k: v for k, v in resolved.jurisdiction.items() if v}
    query["v"] = resolved.widget_sha
    return (f"{get_settings().widget_origin.rstrip('/')}/cards/{resolved.card.product_line}/{resolved.card.workflow}"
            f"/widget.html?{urlencode(query)}")


# --- view and instances ---------------------------------------------------------------------------

@router.get("/stream")
async def stream_many(request: Request, run_id: list[str] = Query(default_factory=list),
                      principal: Principal = Depends(current_principal)) -> StreamingResponse:
    """One SSE connection for every card on a page (a queue shows several), so the browser's per-origin
    connection limit isn't spent on cards. Runs the user can't see are reported as revoked, not streamed."""
    if not run_id or len(run_id) > MAX_STREAM_RUNS:
        raise HTTPException(422, f"give 1 to {MAX_STREAM_RUNS} run_id values")
    runs = await run_in_threadpool(_stream_targets, principal, list(dict.fromkeys(run_id)), False)
    return _sse(request, session_token(request), runs, last_event_id=None)


@router.get("/{run_id}")
def get_view(run_id: str, audience: str = "workbench", principal: Principal = Depends(current_principal)) -> dict:
    if audience != "workbench":
        raise authz.Forbidden("the teams audience is served to the Teams adapter, not to user sessions")
    run, claim = _run_and_claim(run_id)
    return _view(principal, claim.claim_id, audience)


class InstanceRequest(BaseModel):
    audience: str = "workbench"
    display_mode: str = Field(default="inline", pattern="^(inline|fullscreen)$")


@router.post("/{run_id}/instances")
def open_instance(run_id: str, body: InstanceRequest, principal: Principal = Depends(current_principal)) -> dict:
    if body.audience != "workbench":
        raise authz.Forbidden("only the workbench audience opens widgets from a user session")
    run, claim = _run_and_claim(run_id)
    with tx() as conn:
        current = card_view.latest_run(conn, claim.claim_id) or run
        resolved, desc = card_view.describe_for(claim, current, body.audience)
        if body.display_mode not in desc["display_modes"]:
            raise HTTPException(422, f"card does not support {body.display_mode}")
        binding = widget_authz.issue(conn, run_id=run_id, claim=claim, card_sha=resolved.card_sha,
                                     audience=body.audience, actions=desc["actions"], principal=principal)
        view = card_view.build(conn, principal, claim, current, audience=body.audience)
    return {
        "correlation_id": binding["correlation_id"], "expires_at": binding["expires_at"],
        "run_id": run_id, "claim_id": claim.claim_id, "card_id": resolved.card_id, "card_sha": resolved.card_sha,
        "widget_sha": resolved.widget_sha, "title": view["card"]["title"], "widget_url": _widget_url(resolved),
        "display_modes": desc["display_modes"], "resource_uri": desc["resource_uri"], "view": view,
    }


# --- widget tool calls ------------------------------------------------------------------------------

class ToolCall(BaseModel):
    correlation_id: str = Field(min_length=8, max_length=120)
    name: str = Field(max_length=80)
    arguments: dict[str, Any] = Field(default_factory=dict)


def _result(text: str, *, view: dict[str, Any] | None = None, error: str | None = None,
            extra: dict[str, Any] | None = None) -> dict[str, Any]:
    structured: dict[str, Any] = dict(extra or {})
    if view is not None:
        structured["view"] = view
    if error:
        structured["error"] = error
    return {"content": [{"type": "text", "text": text}], "structuredContent": structured, "isError": bool(error)}


def _open_document(principal: Principal, claim: Claim, args: dict[str, Any]) -> dict[str, Any]:
    document_id, page = str(args.get("document_id") or ""), args.get("page")
    if not document_id or not isinstance(page, int):
        return _result("Choose a cited page to preview.", error="bad_arguments")
    with tx() as conn:
        doc = fetch_one(conn, "select document_id from documents where document_id = :d and claim_id = :c",
                        d=document_id, c=claim.claim_id)
        if doc is None:
            return _result("That document isn't part of this claim.", error="document_not_found")
        chunks = fetch_all(conn, """select content from document_chunks
                                    where document_id = :d and claim_id = :c and client_id = :cl and page = :p
                                    order by chunk_index""", d=document_id, c=claim.claim_id, cl=claim.client_id, p=page)
        audit(conn, actor=principal.subject, action="document.page_viewed", claim_id=claim.claim_id,
              document_id=document_id, page=page)
    text = "\n".join(c["content"] for c in chunks)[:PREVIEW_LIMIT]
    return _result(f"{document_id}, page {page}", extra={"document_id": document_id, "page": page, "text": text})


def _dispatch(principal: Principal, claim: Claim, name: str, args: dict[str, Any], action_id: str) -> tuple[int, dict, str]:
    """Run one write action. Returns (status, body, success text)."""
    c = claim.claim_id
    if name == "review.confirm_fact":
        ids = [args["fact_id"]] if args.get("fact_id") else list(args.get("fact_ids") or [])
        if not ids:
            return 422, {"error": "bad_arguments"}, ""
        for fact_id in ids:
            status, body = review.confirm_fact(principal, c, str(fact_id), action_id=f"{action_id}:{fact_id}"[:80])
            if status >= 300:
                return status, body, ""
        return 200, {}, "Fact confirmed" if len(ids) == 1 else f"{len(ids)} facts confirmed"
    if name == "review.edit_fact":
        status, body = review.confirm_fact(principal, c, str(args.get("fact_id") or ""), action_id=action_id,
                                           decision="edit", value=args.get("value"))
        return status, body, "Fact corrected. The deadline is recalculated from the corrected value."
    if name == "review.edit_draft":
        draft = str(args.get("draft") or "")
        if len(draft) > 4000:
            return 422, {"error": "draft_too_long"}, ""
        status, body = review.edit_draft(principal, c, action_id=action_id, review_id=str(args.get("review_id") or ""),
                                         base_draft_sha256=str(args.get("base_draft_sha256") or ""), draft=draft)
        return status, body, "Note saved. Approve it to send it to the claim."
    if name == "review.approve_note":
        try:
            version = int(args.get("claim_version"))
        except (TypeError, ValueError):
            return 422, {"error": "bad_arguments"}, ""
        status, body = review.approve(principal, c, action_id=action_id, review_id=str(args.get("review_id") or ""),
                                      draft_sha256=str(args.get("draft_sha256") or ""), claim_version=version)
        return status, body, f"Note approved for {c} v{version}, sent for write-back"
    if name == "review.request_evidence":
        status, body = review.request_evidence(principal, c, action_id=action_id, need=str(args.get("need") or ""))
        due = body.get("due")
        return status, body, "Request recorded" + (f", follow-up due {due}" if due else "")
    return 422, {"error": "unsupported_action"}, ""


@router.post("/{run_id}/tools/call")
def call_tool(run_id: str, body: ToolCall, principal: Principal = Depends(current_principal)) -> JSONResponse:
    run, claim = _run_and_claim(run_id)
    with engine().connect() as conn:
        try:
            widget_authz.check(conn, correlation_id=body.correlation_id, run_id=run_id, action=body.name,
                               audience="workbench", principal=principal, claim=claim)
        except authz.Forbidden:
            return JSONResponse({"error": "correlation_rejected"}, status_code=403)
    args = dict(body.arguments)
    action_id = str(args.pop("action_id", "") or "")
    if body.name == "card.get_view":
        return JSONResponse(_result("Card refreshed", view=_view(principal, claim.claim_id)))
    if body.name == "card.open_document":
        return JSONResponse(_open_document(principal, claim, args))
    if body.name not in WRITE_ACTIONS:
        return JSONResponse(_result("That action isn't available here.", error="unsupported_action"))
    if not 8 <= len(action_id) <= 80:
        return JSONResponse(_result("That request was missing its action ID. Try again.", error="bad_arguments"))
    try:
        status, result, text = _dispatch(principal, claim, body.name, args, action_id)
    except authz.Forbidden:
        return JSONResponse(_result("You don't have permission to do that on this claim.", error="forbidden",
                                    view=_safe_view(principal, claim.claim_id)))
    view = _safe_view(principal, claim.claim_id)
    if status >= 300:
        code = result.get("error", "conflict")
        return JSONResponse(_result(CONFLICTS.get(code, "That didn't work. Review the latest version."), error=code, view=view))
    return JSONResponse(_result(text + (" (already done)" if result.get("replayed") else ""), view=view))


def _safe_view(principal: Principal, claim_id: str) -> dict[str, Any] | None:
    try:
        return _view(principal, claim_id)
    except (authz.Forbidden, KeyError):
        return None


# --- live stream --------------------------------------------------------------------------------------

def _stream_targets(principal: Principal, run_ids: list[str], strict: bool) -> list[dict[str, Any]]:
    targets = []
    with engine().connect() as conn:
        rows = {r["run_id"]: r for r in fetch_all(conn, "select run_id, claim_id from review_run where run_id = any(:ids)",
                                                  ids=run_ids)}
        for rid in run_ids:
            row = rows.get(rid)
            ok = False
            if row:
                try:
                    ok = authz.can_access_claim(conn, principal, factory.legacy().get_claim(row["claim_id"]))
                except LegacyError:
                    ok = False
            if not ok and strict:
                raise authz.Forbidden("no access to this card")
            targets.append({"run_id": rid, "claim_id": row["claim_id"] if row else None, "ok": ok})
    return targets


def _signatures(claim_ids: list[str]) -> dict[str, tuple[int, int]]:
    with engine().connect() as conn:
        rows = fetch_all(conn, """select subject_ref, max(id) as v, count(*) as n from outbox
                                  where subject_ref = any(:s) group by subject_ref""",
                         s=[f"claim/{c}" for c in claim_ids])
    return {r["subject_ref"].removeprefix("claim/"): (int(r["v"]), int(r["n"])) for r in rows}


def _event(name: str, data: dict[str, Any], event_id: int | None = None) -> str:
    head = f"id: {event_id}\n" if event_id is not None else ""
    return f"{head}event: {name}\ndata: {json.dumps(data, default=str)}\n\n"


def _sse(request: Request, token: str, targets: list[dict[str, Any]], last_event_id: int | None) -> StreamingResponse:
    settings = get_settings()

    async def gen():
        sent: dict[str, tuple[int, int]] = {}
        live = [t for t in targets if t["ok"]]
        yield "retry: 3000\n\n"
        for t in targets:
            if not t["ok"]:
                yield _event("revoked", {"run_id": t["run_id"], "reason": "no_access"})
        idle = 0.0
        first = True
        while live and not await request.is_disconnected():
            try:
                principal = factory.identity().authenticate(token)
            except InvalidSession:
                for t in live:
                    yield _event("revoked", {"run_id": t["run_id"], "reason": "session_ended"})
                return
            sigs = await run_in_threadpool(_signatures, sorted({t["claim_id"] for t in live}))
            due = []
            for t in live:
                sig = sigs.get(t["claim_id"], (0, 0))
                if sent.get(t["run_id"]) == sig:
                    continue
                if first and last_event_id is not None and sig[0] <= last_event_id:
                    sent[t["run_id"]] = sig
                    continue
                due.append((sig, t))
            first = False
            for sig, t in sorted(due, key=lambda item: item[0][0]):
                try:
                    view = await run_in_threadpool(_view, principal, t["claim_id"])
                except (authz.Forbidden, KeyError, LegacyError):
                    live.remove(t)
                    yield _event("revoked", {"run_id": t["run_id"], "reason": "no_access"})
                    continue
                sent[t["run_id"]] = sig
                yield _event("view", {"run_id": t["run_id"], "view_version": view["view_version"], "view": view},
                             view["view_version"])
                idle = 0.0
            if idle >= settings.card_stream_heartbeat_seconds:
                yield ": keepalive\n\n"
                idle = 0.0
            await asyncio.sleep(settings.card_stream_poll_seconds)
            idle += settings.card_stream_poll_seconds

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.get("/{run_id}/stream")
async def stream_one(run_id: str, request: Request, last_event_id: str | None = Header(None),
                     principal: Principal = Depends(current_principal)) -> StreamingResponse:
    targets = await run_in_threadpool(_stream_targets, principal, [run_id], True)
    if targets[0]["claim_id"] is None:
        raise HTTPException(404, "card not found")
    resume = int(last_event_id) if last_event_id and last_event_id.isdigit() else None
    return _sse(request, session_token(request), targets, last_event_id=resume)
