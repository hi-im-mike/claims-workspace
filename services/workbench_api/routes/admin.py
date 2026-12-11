"""Demo controls. Drive the legacy simulator and the shared demo clock. Disabled unless DEMO_ADMIN=1."""
from __future__ import annotations

import os
import smtplib
from datetime import date
from email.message import EmailMessage

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from claims_core import clock
from claims_core.config import get_settings
from claims_core.db import execute, tx

router = APIRouter(prefix="/api/admin", tags=["demo admin"])


def _enabled() -> None:
    if os.environ.get("DEMO_ADMIN", "1") != "1":
        raise HTTPException(404)


def _legacy(method: str, path: str, **kwargs) -> dict:
    response = httpx.request(method, f"{get_settings().legacy_base_url}{path}", timeout=10, **kwargs)
    if response.status_code >= 400:
        raise HTTPException(response.status_code, response.json())
    return response.json()


@router.post("/scenario/{name}")
def scenario(name: str) -> dict:
    _enabled()
    return _legacy("POST", f"/admin/scenario/{name}")


class Fault(BaseModel):
    mode: str
    count: int = 1


@router.post("/faults")
def faults(body: Fault) -> dict:
    _enabled()
    return _legacy("POST", "/admin/faults", json=body.model_dump())


class Clock(BaseModel):
    as_of: date


@router.post("/clock")
def set_clock(body: Clock) -> dict:
    _enabled()
    with tx() as conn:
        execute(conn, """insert into demo_clock (id, as_of) values (1, :d)
                         on conflict (id) do update set as_of = excluded.as_of""", d=body.as_of)
    clock.set_as_of(None)
    _legacy("POST", "/admin/clock", json={"as_of": body.as_of.isoformat()})
    return {"as_of": body.as_of.isoformat()}


@router.post("/reset")
def reset() -> dict:
    """Return to the June 9 starting point: legacy reseeded, workflow state cleared."""
    _enabled()
    _legacy("POST", "/admin/reset")
    with tx() as conn:
        execute(conn, """
            truncate writeback_operations, approvals, reviews, obligations, facts, document_chunks, documents,
                     inbox, outbox, change_feed_cursor, assignments, followups, access_grants, intake_items,
                     intake_cursors, audit.entries, run_token_revocations, widget_correlations restart identity cascade
        """)
        execute(conn, """insert into demo_clock (id, as_of) values (1, :d)
                         on conflict (id) do update set as_of = excluded.as_of""", d=get_settings().demo_as_of)
    return {"reset": True}


class RunTokenRequest(BaseModel):
    claim_id: str
    tools: list[str] = ["get_claim", "list_documents", "search_claim_evidence", "get_obligations"]
    step_id: str = "manual"


@router.post("/run-token")
def run_token(body: RunTokenRequest) -> dict:
    """Mint a short-lived run token for exercising /mcp by hand (demo only; the orchestrator mints its own)."""
    _enabled()
    from claims_adapters import factory
    from claims_core.run_tokens import mint

    claim = factory.legacy().get_claim(body.claim_id)
    return {"token": mint(claim_id=claim.claim_id, client_id=claim.client_id, run_id="manual", step_id=body.step_id,
                          allowed_tools=body.tools, acting_identity="demo-admin")}


@router.get("/claims/{claim_id}/workflow-state")
def workflow_state(claim_id: str) -> dict:
    """Demo inspection of workflow state for one claim. Replaced by the authorized claim API later."""
    _enabled()
    from claims_core.db import engine, fetch_all

    with engine().connect() as conn:
        return {
            "documents": fetch_all(conn, "select document_id, doc_type, status, pages, claim_version from documents where claim_id = :c order by document_id", c=claim_id),
            "facts": fetch_all(conn, "select fact_id, name, value, document_id, page, quote, status, source from facts where claim_id = :c and superseded_at is null order by created_at", c=claim_id),
            "obligation": next(iter(fetch_all(conn, "select obligation_id, rule_id, rule_version, branch, first_payment_due, needs, blockers, labels, provisional, mapper, claim_version, result from obligations where claim_id = :c and superseded_at is null", c=claim_id)), None),
            "review": next(iter(fetch_all(conn, "select review_id, status, claim_version, draft, draft_sha256, flags, ai_mode from reviews where claim_id = :c and status = 'prepared' order by prepared_at desc limit 1", c=claim_id)), None),
        }


class TestEmail(BaseModel):
    subject: str = "FL-10428 updated work status from Bayshore Occupational Health"
    body: str = "Please see the attached work status for Elena Rivera, claim FL-10428."
    sender: str = "records@bayshore-occhealth.example"


@router.post("/send-test-email")
def send_test_email(body: TestEmail | None = None) -> dict:
    _enabled()
    body = body or TestEmail()
    s = get_settings()
    msg = EmailMessage()
    msg["From"] = body.sender
    msg["To"] = "claims-intake@tpa.example"
    msg["Subject"] = body.subject
    msg.set_content(body.body)
    with smtplib.SMTP(s.mailpit_smtp_host, s.mailpit_smtp_port, timeout=5) as smtp:
        smtp.send_message(msg)
    return {"sent": True, "subject": body.subject}
