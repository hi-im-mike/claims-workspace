"""Review preparation: facts -> rules -> obligation -> draft -> review.

Shared by the orchestrator worker (on new evidence) and the API (when an adjuster verifies or edits a
fact). Live claim state always comes from the legacy adapter, never from a cached copy.
"""
from __future__ import annotations

import hashlib
import json
import uuid
from typing import Any

from sqlalchemy.engine import Connection

from claims_adapters import factory

from . import cards, clock, events, mappers
from .db import as_json, audit, execute, fetch_all, fetch_one
from .models import Claim
from .outbox import emit_new
from .ports import ChatMessage

ADJUSTER_SOURCES = ("adjuster",)


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.strip().encode()).hexdigest()


def current_facts(conn: Connection, claim_id: str) -> list[dict[str, Any]]:
    """Latest live fact per name. Adjuster-verified or edited facts outrank model proposals."""
    rows = fetch_all(conn, """
        select * from facts where claim_id = :c and superseded_at is null and status <> 'rejected'
        order by (source = 'adjuster' or status = 'verified') asc, created_at asc
    """, c=claim_id)
    latest: dict[str, dict[str, Any]] = {}
    for row in rows:
        latest[row["name"]] = row
    return list(latest.values())


def save_extraction(conn: Connection, claim: Claim, document_id: str, result: dict[str, Any]) -> list[str]:
    ids: list[str] = []
    for fact in result["facts"]:
        execute(conn, """update facts set superseded_at = now()
                         where claim_id = :c and name = :n and superseded_at is null""",
                c=claim.claim_id, n=fact["name"])
        fact_id = f"fact-{uuid.uuid4().hex[:12]}"
        execute(conn, """insert into facts (fact_id, claim_id, document_id, name, value, page, quote, confidence, source)
                         values (:id, :c, :d, :n, cast(:v as jsonb), :p, :q, :conf, 'model')""",
                id=fact_id, c=claim.claim_id, d=fact["document_id"], n=fact["name"], v=json.dumps(fact["value"]),
                p=fact["page"], q=fact["quote"], conf=fact.get("confidence", 0.9))
        ids.append(fact_id)
    for flag in result.get("flags", []):
        fact_id = f"flag-{uuid.uuid4().hex[:12]}"
        execute(conn, """insert into facts (fact_id, claim_id, document_id, name, value, page, quote, source, status)
                         values (:id, :c, :d, :n, cast(:v as jsonb), :p, :q, 'model', 'flag')""",
                id=fact_id, c=claim.claim_id, d=flag["document_id"], n=f"flag:{flag['flag']}",
                v=json.dumps(True), p=flag["page"], q=flag["quote"])
        ids.append(fact_id)
    return ids


def flags_for(conn: Connection, claim_id: str) -> list[dict[str, Any]]:
    return fetch_all(conn, """select fact_id, name, document_id, page, quote from facts
                              where claim_id = :c and status = 'flag' and superseded_at is null""", c=claim_id)


def _draft(claim: Claim, wf_ctx: dict[str, Any], result: dict[str, Any], facts: list[dict[str, Any]]) -> str:
    context = {
        "claim": {"claim_id": claim.claim_id, "product_line": claim.product_line, "claimant": claim.claimant,
                  "jurisdiction": claim.jurisdiction.model_dump(),
                  "loss_date": claim.loss_date.isoformat() if claim.loss_date else None},
        "obligation": result,
        "facts": [{"name": f["name"], "value": f["value"], "document_id": f.get("document_id"), "page": f.get("page"),
                   "quote": f.get("quote")} for f in facts if not f["name"].startswith("flag:")],
    }
    messages = [
        ChatMessage(role="system", content="\n\n".join(filter(None, [
            cards.load_prompt("_shared", "system_policy"), wf_ctx.get("prompt"), wf_ctx.get("instructions")]))),
        ChatMessage(role="user", content=json.dumps(context, default=str)),
    ]
    raw = factory.chat_model().complete(messages, task="draft_note", tier="medium", json_schema={
        "type": "object", "properties": {"draft": {"type": "string"}}, "required": ["draft"]}, context=context)
    return json.loads(raw)["draft"].strip()


def _due(result: dict[str, Any]) -> str | None:
    if result.get("first_payment_due"):
        return result["first_payment_due"]
    return next((v for k, v in result.items() if k.endswith(("_due", "_deadline")) and v), None)


def prepare_review(conn: Connection, claim_id: str, *, actor: str = "svc:workflow", reason: str = "") -> dict[str, Any] | None:
    legacy = factory.legacy()
    claim = legacy.get_claim(claim_id)
    try:
        wf = cards.get_workflow(claim.product_line)
    except KeyError:
        return None
    documents = legacy.list_documents(claim_id)
    facts = current_facts(conn, claim_id)
    mapper = mappers.load(claim.product_line, wf.id)
    mapped = mappers.apply(mapper, claim, documents, facts) if mapper else mappers.fallback(claim, documents, facts)
    inputs, conflicts = mapped["inputs"], mapped["conflicts"]
    evaluation = factory.rules().evaluate(product_line=claim.product_line, jurisdiction=claim.jurisdiction.model_dump(),
                                          workflow=wf.id, facts=inputs, as_of=clock.today())
    result = evaluation["result"]

    obligation_id = f"obl-{uuid.uuid4().hex[:12]}"
    execute(conn, "update obligations set superseded_at = now() where claim_id = :c and superseded_at is null", c=claim_id)
    execute(conn, """
        insert into obligations (obligation_id, claim_id, product_line, workflow, rule_id, rule_version, branch,
            first_payment_due, needs, blockers, labels, inputs, inputs_sha256, trace, claim_version, result,
            rule_versions, pack_sha256, provisional, mapper, provenance)
        values (:id, :c, :pl, :wf, :rid, :rv, :branch, :due, cast(:needs as jsonb), cast(:blockers as jsonb),
            cast(:labels as jsonb), cast(:inputs as jsonb), :ish, cast(:trace as jsonb), :ver, cast(:result as jsonb),
            cast(:rvs as jsonb), :psha, :prov, :mapper, cast(:provenance as jsonb))
    """, id=obligation_id, c=claim_id, pl=claim.product_line, wf=wf.id, rid=result.get("rule_id", "none"),
            rv=result.get("rule_version", "none"), branch=result.get("branch") or result.get("outcome"),
            due=result.get("first_payment_due"), needs=as_json(result["needs"]), blockers=as_json(result["blockers"]),
            labels=as_json(result["labels"]), inputs=as_json(inputs), ish=evaluation["inputs_sha256"],
            trace=as_json(evaluation["trace"]), ver=claim.claim_version, result=as_json(result),
            rvs=as_json(evaluation["rule_versions"]), psha=evaluation["pack"]["sha256"],
            prov=mapped["provisional"], mapper=mapped["mapper"], provenance=as_json(mapped["provenance"]))
    subject = f"claim/{claim_id}"
    correlation = f"review-{claim_id}-v{claim.claim_version}"
    emit_new(conn, events.OBLIGATION_CALCULATED, subject_ref=subject, correlation_id=correlation,
             claim_id=claim_id, claim_version=claim.claim_version, obligation_id=obligation_id,
             rule_id=result.get("rule_id"), rule_version=result.get("rule_version"),
             branch=result.get("branch") or result.get("outcome"), due=_due(result),
             first_payment_due=result.get("first_payment_due"), blockers=result["blockers"], needs=result["needs"],
             labels=result["labels"], provisional=mapped["provisional"])

    wf_ctx = cards.workflow_context(claim.product_line, wf.id)
    draft = _draft(claim, wf_ctx, result, facts)
    draft_sha = sha256_text(draft)
    flags = [dict(f) for f in flags_for(conn, claim_id)] + conflicts

    existing = fetch_one(conn, """select review_id from reviews where claim_id = :c and status = 'prepared'
                                  and claim_version = :v and draft_sha256 = :s""",
                         c=claim_id, v=claim.claim_version, s=draft_sha)
    execute(conn, """update reviews set status = 'superseded', updated_at = now()
                     where claim_id = :c and status = 'prepared' and review_id <> coalesce(:keep, '')""",
            c=claim_id, keep=existing["review_id"] if existing else None)
    if existing:
        execute(conn, "update reviews set obligation_id = :o, flags = cast(:f as jsonb), updated_at = now() where review_id = :r",
                o=obligation_id, f=as_json(flags), r=existing["review_id"])
        return fetch_one(conn, "select * from reviews where review_id = :r", r=existing["review_id"])

    review_id = f"rev-{claim_id}-{uuid.uuid4().hex[:8]}"
    execute(conn, """
        insert into reviews (review_id, claim_id, product_line, workflow, claim_version, obligation_id, draft,
                             draft_sha256, flags, facts_snapshot, ai_mode)
        values (:r, :c, :pl, :wf, :v, :o, :d, :s, cast(:f as jsonb), cast(:snap as jsonb), :mode)
    """, r=review_id, c=claim_id, pl=claim.product_line, wf=wf.id, v=claim.claim_version, o=obligation_id, d=draft,
            s=draft_sha, f=as_json(flags), snap=as_json([{k: f.get(k) for k in ("fact_id", "name", "value", "status")} for f in facts]),
            mode=factory.ai_mode())
    emit_new(conn, events.REVIEW_PREPARED, subject_ref=subject, correlation_id=correlation, claim_id=claim_id,
             claim_version=claim.claim_version, review_id=review_id, obligation_id=obligation_id, draft_sha256=draft_sha)
    audit(conn, actor=actor, action="review.prepared", claim_id=claim_id, review_id=review_id, reason=reason,
          rule_versions=evaluation["rule_versions"], inputs_sha256=evaluation["inputs_sha256"])
    return fetch_one(conn, "select * from reviews where review_id = :r", r=review_id)
