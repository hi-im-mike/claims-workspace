"""Review orchestration: a Postgres-persisted run state machine per (claim, workflow).

The orchestrator worker calls `advance` for every trigger event; the review API calls the checkpoint
helpers. Live claim state always comes from the legacy adapter, never from a cached copy.

Run statuses: pending -> running -> waiting_human | waiting_event -> completed | superseded | failed.
A partial unique index keeps one active run per (claim_id, workflow_id), and a transaction-scoped
advisory lock serialises advancing it. A new claim_version supersedes the active run.

Steps: map_facts (card mapper, code) -> calculate_obligation (rules engine, provisional on proposed
facts) -> draft_note (model, medium tier) -> checkpoints fact_review / note_approval. Each step records
a `step_key` (hash of claim, step, card_sha, inputs and claim_version). A completed step with the same
key whose output is still current is reused instead of re-run, so redeliveries and fact confirmations
that don't change the draft keep `draft_sha256` stable. Model output is cached by
hash(task, tier, deployment, messages), so retries never re-bill or change a draft.
"""
from __future__ import annotations

import hashlib
import inspect
import json
import uuid
from datetime import datetime, time, timezone
from typing import Any

from sqlalchemy.engine import Connection

from claims_adapters import factory

from . import cards, clock, events, mappers, run_tokens
from .config import get_settings
from .db import as_json, audit, execute, fetch_all, fetch_one
from .models import Claim
from .outbox import emit_new
from .ports import ChatMessage

ACTIVE = ("pending", "running", "waiting_human", "waiting_event")
MAX_MODEL_CALLS = 12
WRITEBACK_STEPS = ("write_back", "reconcile")


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.strip().encode()).hexdigest()


def _hash(*parts: Any) -> str:
    return hashlib.sha256(json.dumps(parts, sort_keys=True, default=str).encode()).hexdigest()


# --- facts ---------------------------------------------------------------------------------------

def current_facts(conn: Connection, claim_id: str) -> list[dict[str, Any]]:
    """Latest live fact per name. Adjuster-verified or edited facts outrank model proposals."""
    rows = fetch_all(conn, """
        select * from facts where claim_id = :c and superseded_at is null and status <> 'rejected'
        order by (source = 'adjuster' or status in ('verified', 'edited')) asc, created_at asc
    """, c=claim_id)
    latest: dict[str, dict[str, Any]] = {}
    for row in rows:
        latest[row["name"]] = row
    return list(latest.values())


def unconfirmed_facts(facts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [f for f in facts if not f["name"].startswith("flag:") and f["status"] == "proposed"
            and f["source"] != "adjuster"]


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


# --- runs ----------------------------------------------------------------------------------------

def _jurisdiction_kwargs(fn: Any, claim: Claim) -> dict[str, Any]:
    return {"jurisdiction": claim.jurisdiction.model_dump()} if "jurisdiction" in inspect.signature(fn).parameters else {}


def card_workflow(claim: Claim, workflow_id: str | None = None) -> cards.Workflow:
    """The claim's workflow with state/county/city overlays applied when the card contract supports them."""
    return cards.get_workflow(claim.product_line, workflow_id, **_jurisdiction_kwargs(cards.get_workflow, claim))


def card_context(claim: Claim, workflow_id: str | None = None) -> dict[str, Any]:
    return cards.workflow_context(claim.product_line, workflow_id, **_jurisdiction_kwargs(cards.workflow_context, claim))


def resolved_card(claim: Claim, workflow_id: str) -> Any | None:
    """The resolved card (cards.resolve, product-lines contract), or None before that contract is present."""
    resolve = getattr(cards, "resolve", None)
    return resolve(claim.product_line, workflow_id, claim.jurisdiction.model_dump()) if resolve else None


def max_model_calls(claim: Claim, workflow_id: str) -> int:
    resolved = resolved_card(claim, workflow_id)
    budget = getattr(resolved.card, "budget", None) if resolved else None
    return getattr(budget, "max_model_calls", None) or MAX_MODEL_CALLS


def card_ref(conn: Connection, claim: Claim, workflow_id: str) -> tuple[str, str]:
    """(card_id, card_sha) pinned on the run. With the resolved-card contract, card_sha includes widget_sha
    and the resolved card is recorded under it; otherwise it hashes the product-line card and mapper."""
    resolved = resolved_card(claim, workflow_id)
    if resolved is not None:
        if hasattr(cards, "record_version"):
            cards.record_version(conn, resolved)
        return resolved.card_id, resolved.card_sha
    product_line = claim.product_line
    root = get_settings().product_lines_dir
    digest = hashlib.sha256()
    for path in (root / product_line / "card.yaml", mappers.mapper_path(product_line, workflow_id)):
        if path.exists():
            digest.update(path.read_bytes())
    return f"{product_line}.{workflow_id}", digest.hexdigest()


def lock(conn: Connection, claim_id: str, workflow_id: str) -> None:
    execute(conn, "select pg_advisory_xact_lock(hashtextextended(:k, 0))", k=f"run:{claim_id}:{workflow_id}")


def active_run(conn: Connection, claim_id: str, workflow_id: str | None = None) -> dict[str, Any] | None:
    return fetch_one(conn, f"""select * from review_run where claim_id = :c and status in {ACTIVE}
                              and (cast(:w as text) is null or workflow_id = :w)
                              order by created_at desc limit 1""", c=claim_id, w=workflow_id)


def get_run(conn: Connection, run_id: str) -> dict[str, Any] | None:
    return fetch_one(conn, "select * from review_run where run_id = :r", r=run_id)


def set_run(conn: Connection, run_id: str, **fields: Any) -> None:
    assignments = ", ".join(f"{k} = :{k}" for k in fields)
    execute(conn, f"update review_run set {assignments}, updated_at = now() where run_id = :run_id",
            run_id=run_id, **fields)


def _start_run(conn: Connection, claim: Claim, workflow_id: str, *, status: str, step: str | None) -> dict[str, Any]:
    card_id, card_sha = card_ref(conn, claim, workflow_id)
    run_id = f"run-{uuid.uuid4().hex[:16]}"
    execute(conn, """insert into review_run (run_id, tenant_id, claim_id, workflow_id, card_id, card_sha,
                         claim_version, status, current_step, correlation_id)
                     values (:r, :t, :c, :w, :card, :sha, :v, :s, :step, :corr)""",
            r=run_id, t=get_settings().tenant_id, c=claim.claim_id, w=workflow_id, card=card_id, sha=card_sha,
            v=claim.claim_version, s=status, step=step, corr=f"review-{claim.claim_id}-v{claim.claim_version}")
    return get_run(conn, run_id)


def _supersede(conn: Connection, run: dict[str, Any], *, by: str | None, reason: str) -> None:
    for cp in fetch_all(conn, "select * from checkpoint where run_id = :r and status = 'open'", r=run["run_id"]):
        close_checkpoint(conn, cp, status="voided", resolved_by="svc:workflow", resolution=reason)
    if run["review_id"]:
        review = fetch_one(conn, "select * from reviews where review_id = :r", r=run["review_id"])
        if review and review["status"] == "approved":
            void_live_approval(conn, review, reason=reason, actor="svc:workflow", reopen=False)
        execute(conn, """update reviews set status = 'superseded', updated_at = now()
                         where review_id = :r and status in ('prepared')""", r=run["review_id"])
    set_run(conn, run["run_id"], status="superseded", superseded_by=by, error=reason)
    _revoke_tokens(conn, run["run_id"], "superseded")


def fail_run(conn: Connection, run_id: str, *, reason: str, claim_id: str) -> None:
    run = get_run(conn, run_id)
    if not run or run["status"] not in ACTIVE:
        return
    open_checkpoint(conn, run, "escalation", required_role="supervisor", payload={"reason": reason})
    set_run(conn, run_id, status="failed", current_step="escalation", error=reason)
    _revoke_tokens(conn, run_id, "failed")
    audit(conn, actor="svc:workflow", action="run.failed", claim_id=claim_id, run_id=run_id, reason=reason)


# --- checkpoints ---------------------------------------------------------------------------------

def open_checkpoint(conn: Connection, run: dict[str, Any], kind: str, *, required_role: str = "adjuster",
                    payload: dict[str, Any] | None = None, due_at: datetime | None = None) -> dict[str, Any]:
    existing = fetch_one(conn, "select * from checkpoint where run_id = :r and kind = :k and status = 'open'",
                         r=run["run_id"], k=kind)
    if existing and existing["payload_ref"] == (payload or {}):
        return existing
    if existing:
        close_checkpoint(conn, existing, status="voided", resolved_by="svc:workflow", resolution="replaced")
    checkpoint_id = f"cp-{uuid.uuid4().hex[:16]}"
    execute(conn, """insert into checkpoint (checkpoint_id, run_id, claim_id, kind, payload_ref, required_role, due_at)
                     values (:id, :r, :c, :k, cast(:p as jsonb), :role, :due)""",
            id=checkpoint_id, r=run["run_id"], c=run["claim_id"], k=kind, p=as_json(payload or {}),
            role=required_role, due=due_at)
    emit_new(conn, events.CHECKPOINT_OPENED, subject_ref=f"claim/{run['claim_id']}",
             correlation_id=run["correlation_id"], claim_id=run["claim_id"], claim_version=run["claim_version"],
             run_id=run["run_id"], checkpoint_id=checkpoint_id, kind=kind)
    return fetch_one(conn, "select * from checkpoint where checkpoint_id = :id", id=checkpoint_id)


def close_checkpoint(conn: Connection, cp: dict[str, Any], *, status: str, resolved_by: str, resolution: str) -> None:
    updated = execute(conn, """update checkpoint set status = :s, resolved_by = :by, resolution = :res, resolved_at = now()
                               where checkpoint_id = :id and status = 'open'""",
                      s=status, by=resolved_by, res=resolution, id=cp["checkpoint_id"])
    if updated:
        run = get_run(conn, cp["run_id"])
        emit_new(conn, events.CHECKPOINT_RESOLVED, subject_ref=f"claim/{cp['claim_id']}",
                 correlation_id=run["correlation_id"], claim_id=cp["claim_id"], run_id=cp["run_id"],
                 checkpoint_id=cp["checkpoint_id"], kind=cp["kind"], resolution=resolution, status=status)


def open_checkpoints(conn: Connection, run_id: str) -> list[dict[str, Any]]:
    return fetch_all(conn, "select * from checkpoint where run_id = :r and status = 'open' order by created_at", r=run_id)


def void_live_approval(conn: Connection, review: dict[str, Any], *, reason: str, actor: str,
                       reopen: bool = True) -> bool:
    """Void the review's live approval if write-back hasn't started. Returns False when it's too late."""
    approval = fetch_one(conn, "select * from approvals where review_id = :r and voided_at is null for update",
                         r=review["review_id"])
    if not approval:
        return True
    op = fetch_one(conn, "select * from writeback_operations where approval_id = :a for update",
                   a=approval["approval_id"])
    if op and op["status"] not in ("pending",):
        return False
    execute(conn, "update approvals set voided_at = now(), void_reason = :why where approval_id = :a",
            why=reason, a=approval["approval_id"])
    if op:
        execute(conn, """update writeback_operations set status = 'cancelled', last_error = :why, updated_at = now()
                         where operation_id = :o""", why=reason, o=op["operation_id"])
    execute(conn, "update reviews set status = 'prepared', updated_at = now() where review_id = :r and status = 'approved'",
            r=review["review_id"])
    audit(conn, actor=actor, action="approval.voided", claim_id=review["claim_id"], review_id=review["review_id"],
          approval_id=approval["approval_id"], reason=reason)
    run = get_run(conn, review["run_id"]) if review.get("run_id") else None
    if reopen and run and run["status"] in ACTIVE:
        fresh = fetch_one(conn, "select * from reviews where review_id = :r", r=review["review_id"])
        open_note_approval(conn, run, fresh)
    return True


def open_note_approval(conn: Connection, run: dict[str, Any], review: dict[str, Any]) -> None:
    obligation = fetch_one(conn, "select first_payment_due from obligations where obligation_id = :o",
                           o=review["obligation_id"]) if review["obligation_id"] else None
    due = obligation and obligation["first_payment_due"]
    open_checkpoint(conn, run, "note_approval", payload={
        "review_id": review["review_id"], "draft_sha256": review["draft_sha256"],
        "claim_version": review["claim_version"]},
        due_at=datetime.combine(due, time(23, 59), tzinfo=timezone.utc) if due else None)
    pending_facts = fetch_one(conn, "select 1 from checkpoint where run_id = :r and kind = 'fact_review' and status = 'open'",
                              r=run["run_id"])
    set_run(conn, run["run_id"], status="waiting_human", current_step="fact_review" if pending_facts else "note_approval")


# --- steps ---------------------------------------------------------------------------------------

def _reusable(conn: Connection, claim_id: str, key: str) -> dict[str, Any] | None:
    return fetch_one(conn, """select rs.run_id, rs.output_ref from run_step rs join review_run r using (run_id)
                              where rs.step_key = :k and rs.status = 'completed' and r.claim_id = :c
                              order by rs.finished_at desc limit 1""", k=key, c=claim_id)


def _record_step(conn: Connection, run: dict[str, Any], step_id: str, key: str, *, inputs: dict[str, Any],
                 output: dict[str, Any], tier: str | None = None, cache_hit: bool = False,
                 reused_from: str | None = None) -> None:
    attempt = fetch_one(conn, "select coalesce(max(attempt), 0) + 1 as n from run_step where run_id = :r and step_id = :s",
                        r=run["run_id"], s=step_id)["n"]
    execute(conn, """insert into run_step (run_id, step_id, attempt, step_key, status, input_ref, output_ref, model_tier,
                         cache_hit, reused_from, finished_at)
                     values (:r, :s, :a, :k, 'completed', cast(:i as jsonb), cast(:o as jsonb), :tier, :hit, :reused, clock_timestamp())""",
            r=run["run_id"], s=step_id, a=attempt, k=key, i=as_json(inputs), o=as_json(output), tier=tier,
            hit=cache_hit, reused=reused_from)
    set_run(conn, run["run_id"], current_step=step_id)


def step_key(run: dict[str, Any], step_id: str, inputs: Any) -> str:
    return _hash(run["claim_id"], step_id, run["card_sha"], inputs, run["claim_version"])


def step_token(conn: Connection, run: dict[str, Any], claim: Claim, step_id: str) -> tuple[str, dict[str, Any]]:
    """Mint the step's run token (tools clamped to the card workflow ceiling, service identity).
    Returns the token and a reference safe to store: allowed tools and jti, never the token itself."""
    resolved = resolved_card(claim, run["workflow_id"])
    step = next((st for st in getattr(resolved.card, "steps", []) if st.id == step_id), None) if resolved else None
    ceiling = card_workflow(claim, run["workflow_id"]).tools
    tools = list(getattr(step, "tools", None) or ceiling)
    if hasattr(run_tokens, "mint_for_step"):
        token = run_tokens.mint_for_step(conn, claim=claim, run_id=run["run_id"], step_id=step_id, tools=tools,
                                         workflow_id=run["workflow_id"])
    else:
        token = run_tokens.mint(claim_id=claim.claim_id, client_id=claim.client_id, run_id=run["run_id"],
                                step_id=step_id, allowed_tools=[t for t in tools if t in ceiling])
    claims = run_tokens.verify(token)
    return token, {"allowed_tools": claims.allowed_tools, "jti": claims.jti, "acting_identity": claims.acting_identity}


def _revoke_tokens(conn: Connection, run_id: str, reason: str) -> None:
    if hasattr(run_tokens, "revoke_run"):
        run_tokens.revoke_run(conn, run_id, reason)


def cached_complete(conn: Connection, messages: list[ChatMessage], *, task: str, tier: str,
                    json_schema: dict[str, Any] | None, context: dict[str, Any]) -> tuple[str, bool]:
    s = get_settings()
    deployment = "offline" if factory.ai_mode() == "offline" else getattr(s, f"foundry_tier_{tier}", tier)
    key = _hash(task, tier, deployment, [m.model_dump() for m in messages], json_schema)
    hit = fetch_one(conn, "update model_call_cache set hits = hits + 1 where cache_key = :k returning response", k=key)
    if hit:
        return hit["response"], True
    raw = factory.chat_model().complete(messages, task=task, tier=tier, json_schema=json_schema, context=context)
    execute(conn, """insert into model_call_cache (cache_key, task, tier, deployment, response)
                     values (:k, :t, :tier, :d, :r) on conflict do nothing""", k=key, t=task, tier=tier, d=deployment, r=raw)
    return raw, False


def _draft_messages(claim: Claim, wf_ctx: dict[str, Any], result: dict[str, Any],
                    facts: list[dict[str, Any]]) -> tuple[list[ChatMessage], dict[str, Any]]:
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
    return messages, context


DRAFT_SCHEMA = {"type": "object", "properties": {"draft": {"type": "string"}}, "required": ["draft"]}


def _due(result: dict[str, Any]) -> str | None:
    if result.get("first_payment_due"):
        return result["first_payment_due"]
    return next((v for k, v in result.items() if k.endswith(("_due", "_deadline")) and v), None)


def with_missing_needs(result: dict[str, Any], missing: list[str]) -> dict[str, Any]:
    """Required mapper inputs with no value are evidence the claim still needs, alongside the engine's needs."""
    needs = list(result.get("needs") or [])
    return {**result, "needs": needs + [m for m in missing if m not in needs]}


def _calculate(conn: Connection, run: dict[str, Any], claim: Claim, wf_id: str, mapped: dict[str, Any]) -> dict[str, Any]:
    inputs = mapped["inputs"]
    key_inputs = {"inputs": inputs, "provisional": mapped["provisional"], "as_of": clock.today(),
                  "jurisdiction": claim.jurisdiction.model_dump(), "mapper": mapped["mapper"]}
    key = step_key(run, "calculate_obligation", key_inputs)
    prior = _reusable(conn, claim.claim_id, key)
    if prior:
        row = fetch_one(conn, "select * from obligations where obligation_id = :o and superseded_at is null",
                        o=prior["output_ref"]["obligation_id"])
        if row:
            _record_step(conn, run, "calculate_obligation", key, inputs=key_inputs, output=prior["output_ref"],
                         reused_from=prior["run_id"])
            return row
    evaluation = factory.rules().evaluate(product_line=claim.product_line, jurisdiction=claim.jurisdiction.model_dump(),
                                          workflow=wf_id, facts=inputs, as_of=clock.today())
    result = with_missing_needs(evaluation["result"], mapped["missing"])
    obligation_id = f"obl-{uuid.uuid4().hex[:12]}"
    execute(conn, "update obligations set superseded_at = now() where claim_id = :c and superseded_at is null", c=claim.claim_id)
    execute(conn, """
        insert into obligations (obligation_id, claim_id, product_line, workflow, rule_id, rule_version, branch,
            first_payment_due, needs, blockers, labels, inputs, inputs_sha256, trace, claim_version, result,
            rule_versions, pack_sha256, provisional, mapper, provenance)
        values (:id, :c, :pl, :wf, :rid, :rv, :branch, :due, cast(:needs as jsonb), cast(:blockers as jsonb),
            cast(:labels as jsonb), cast(:inputs as jsonb), :ish, cast(:trace as jsonb), :ver, cast(:result as jsonb),
            cast(:rvs as jsonb), :psha, :prov, :mapper, cast(:provenance as jsonb))
    """, id=obligation_id, c=claim.claim_id, pl=claim.product_line, wf=wf_id, rid=result.get("rule_id", "none"),
            rv=result.get("rule_version", "none"), branch=result.get("branch") or result.get("outcome"),
            due=result.get("first_payment_due"), needs=as_json(result["needs"]), blockers=as_json(result["blockers"]),
            labels=as_json(result["labels"]), inputs=as_json(inputs), ish=evaluation["inputs_sha256"],
            trace=as_json(evaluation["trace"]), ver=claim.claim_version, result=as_json(result),
            rvs=as_json(evaluation["rule_versions"]), psha=evaluation["pack"]["sha256"],
            prov=mapped["provisional"], mapper=mapped["mapper"], provenance=as_json(mapped["provenance"]))
    emit_new(conn, events.OBLIGATION_CALCULATED, subject_ref=f"claim/{claim.claim_id}", correlation_id=run["correlation_id"],
             claim_id=claim.claim_id, claim_version=claim.claim_version, obligation_id=obligation_id, run_id=run["run_id"],
             rule_id=result.get("rule_id"), rule_version=result.get("rule_version"),
             branch=result.get("branch") or result.get("outcome"), due=_due(result),
             first_payment_due=result.get("first_payment_due"), blockers=result["blockers"], needs=result["needs"],
             labels=result["labels"], provisional=mapped["provisional"])
    set_run(conn, run["run_id"], rule_pack_version=evaluation["pack"]["pack_version"], mapper=mapped["mapper"])
    output = {"obligation_id": obligation_id, "pack_version": evaluation["pack"]["pack_version"],
              "inputs_sha256": evaluation["inputs_sha256"]}
    _record_step(conn, run, "calculate_obligation", key, inputs=key_inputs, output=output)
    return fetch_one(conn, "select * from obligations where obligation_id = :o", o=obligation_id)


def _draft_review(conn: Connection, run: dict[str, Any], claim: Claim, wf_id: str, obligation: dict[str, Any],
                  facts: list[dict[str, Any]], conflicts: list[dict[str, Any]], reason: str) -> dict[str, Any] | None:
    subject = f"claim/{claim.claim_id}"
    wf_ctx = card_context(claim, wf_id)
    messages, context = _draft_messages(claim, wf_ctx, obligation["result"], facts)
    key_inputs = {"obligation": obligation["result"], "facts": context["facts"]}
    key = step_key(run, "draft_note", key_inputs)
    flags = [dict(f) for f in flags_for(conn, claim.claim_id)] + conflicts

    prior = _reusable(conn, claim.claim_id, key)
    if prior:
        review = fetch_one(conn, "select * from reviews where review_id = :r and status in ('prepared', 'approved')",
                           r=prior["output_ref"]["review_id"])
        if review:
            execute(conn, """update reviews set obligation_id = :o, flags = cast(:f as jsonb), run_id = :run,
                             updated_at = now() where review_id = :r""",
                    o=obligation["obligation_id"], f=as_json(flags), run=run["run_id"], r=review["review_id"])
            _record_step(conn, run, "draft_note", key, inputs=key_inputs, output=prior["output_ref"],
                         tier="medium", reused_from=prior["run_id"])
            return fetch_one(conn, "select * from reviews where review_id = :r", r=review["review_id"])

    if run["budget_used"] >= max_model_calls(claim, wf_id):
        open_checkpoint(conn, run, "escalation", required_role="supervisor", payload={"reason": "model_budget_exhausted"})
        set_run(conn, run["run_id"], status="waiting_human", current_step="escalation")
        return None
    _token, token_ref = step_token(conn, run, claim, "draft_note")
    key_inputs = {**key_inputs, "run_token": token_ref}
    raw, hit = cached_complete(conn, messages, task="draft_note", tier="medium", json_schema=DRAFT_SCHEMA, context=context)
    if not hit:
        execute(conn, "update review_run set budget_used = budget_used + 1 where run_id = :r", r=run["run_id"])
        run["budget_used"] += 1
    draft = json.loads(raw)["draft"].strip()
    draft_sha = sha256_text(draft)

    same = fetch_one(conn, """select * from reviews where claim_id = :c and claim_version = :v and draft_sha256 = :s
                              and status in ('prepared', 'approved') order by prepared_at desc limit 1""",
                     c=claim.claim_id, v=claim.claim_version, s=draft_sha)
    if same:
        execute(conn, """update reviews set obligation_id = :o, flags = cast(:f as jsonb), run_id = :run,
                         updated_at = now() where review_id = :r""",
                o=obligation["obligation_id"], f=as_json(flags), run=run["run_id"], r=same["review_id"])
        _record_step(conn, run, "draft_note", key, inputs=key_inputs,
                     output={"review_id": same["review_id"], "draft_sha256": draft_sha}, tier="medium", cache_hit=hit)
        return fetch_one(conn, "select * from reviews where review_id = :r", r=same["review_id"])

    for old in fetch_all(conn, "select * from reviews where claim_id = :c and status in ('prepared', 'approved')",
                         c=claim.claim_id):
        if old["status"] == "approved" and not void_live_approval(conn, old, reason="redrafted", actor="svc:workflow",
                                                                   reopen=False):
            continue
        execute(conn, "update reviews set status = 'superseded', updated_at = now() where review_id = :r", r=old["review_id"])

    review_id = f"rev-{claim.claim_id}-{uuid.uuid4().hex[:8]}"
    execute(conn, """
        insert into reviews (review_id, claim_id, product_line, workflow, claim_version, obligation_id, draft,
                             draft_sha256, flags, facts_snapshot, ai_mode, run_id)
        values (:r, :c, :pl, :wf, :v, :o, :d, :s, cast(:f as jsonb), cast(:snap as jsonb), :mode, :run)
    """, r=review_id, c=claim.claim_id, pl=claim.product_line, wf=wf_id, v=claim.claim_version,
            o=obligation["obligation_id"], d=draft, s=draft_sha, f=as_json(flags),
            snap=as_json([{k: f.get(k) for k in ("fact_id", "name", "value", "status")} for f in facts]),
            mode=factory.ai_mode(), run=run["run_id"])
    emit_new(conn, events.REVIEW_PREPARED, subject_ref=subject, correlation_id=run["correlation_id"], claim_id=claim.claim_id,
             claim_version=claim.claim_version, review_id=review_id, obligation_id=obligation["obligation_id"],
             draft_sha256=draft_sha, run_id=run["run_id"])
    audit(conn, actor="svc:workflow", action="review.prepared", claim_id=claim.claim_id, review_id=review_id,
          run_id=run["run_id"], reason=reason, rule_versions=obligation["rule_versions"],
          inputs_sha256=obligation["inputs_sha256"])
    _record_step(conn, run, "draft_note", key, inputs=key_inputs,
                 output={"review_id": review_id, "draft_sha256": draft_sha}, tier="medium", cache_hit=hit)
    return fetch_one(conn, "select * from reviews where review_id = :r", r=review_id)


def documents_pending(conn: Connection, documents: list[Any]) -> list[str]:
    """Legacy documents whose extraction hasn't produced review.fact.proposed yet (the outbox is the event log)."""
    ids = [d.document_id for d in documents]
    if not ids:
        return []
    done = {r["d"] for r in fetch_all(conn, """select distinct envelope->'payload'->>'document_id' as d from outbox
                                              where event_type = :t and envelope->'payload'->>'document_id' = any(:ids)""",
                                      t=events.REVIEW_FACT_PROPOSED, ids=ids)}
    return [i for i in ids if i not in done]


def _execute(conn: Connection, run: dict[str, Any], claim: Claim, wf_id: str, reason: str) -> dict[str, Any] | None:
    documents = factory.legacy().list_documents(claim.claim_id)
    pending_docs = documents_pending(conn, documents)
    if pending_docs:
        set_run(conn, run["run_id"], status="waiting_event", current_step="await_documents")
        return None
    set_run(conn, run["run_id"], status="running")
    facts = current_facts(conn, claim.claim_id)

    mapper = mappers.load(claim.product_line, wf_id)
    mapped = mappers.apply(mapper, claim, documents, facts) if mapper else mappers.fallback(claim, documents, facts)
    map_inputs = {"facts": sorted([(f["fact_id"], f["status"]) for f in facts]),
                  "doc_types": sorted({d.doc_type for d in documents}), "mapper": mapped["mapper"]}
    _record_step(conn, run, "map_facts", step_key(run, "map_facts", map_inputs), inputs=map_inputs,
                 output={"inputs": mapped["inputs"], "missing": mapped["missing"], "provisional": mapped["provisional"]})

    obligation = _calculate(conn, run, claim, wf_id, mapped)
    review = _draft_review(conn, run, claim, wf_id, obligation, facts, mapped["conflicts"], reason)
    if review is None:
        return None

    pending = unconfirmed_facts(facts)
    if pending:
        open_checkpoint(conn, run, "fact_review", payload={"fact_ids": sorted(f["fact_id"] for f in pending)})
    else:
        cp = fetch_one(conn, "select * from checkpoint where run_id = :r and kind = 'fact_review' and status = 'open'",
                       r=run["run_id"])
        if cp:
            close_checkpoint(conn, cp, status="resolved", resolved_by="svc:workflow", resolution="all_facts_confirmed")
    set_run(conn, run["run_id"], review_id=review["review_id"])
    run = get_run(conn, run["run_id"])
    if review["status"] == "approved":
        set_run(conn, run["run_id"], status="waiting_event", current_step="write_back")
    else:
        open_note_approval(conn, run, review)
    return review


def advance(conn: Connection, claim_id: str, *, trigger: str, workflow_id: str | None = None) -> dict[str, Any] | None:
    """Advance the claim's active run for one trigger event. Returns the run, or None if no card applies."""
    claim = factory.legacy().get_claim(claim_id)
    try:
        wf = card_workflow(claim, workflow_id)
    except KeyError:
        return None
    lock(conn, claim_id, wf.id)
    run = active_run(conn, claim_id, wf.id)

    if run and run["status"] == "waiting_event" and run["current_step"] in WRITEBACK_STEPS \
            and trigger != events.LEGACY_DOCUMENT_ADDED:
        return run
    if run and trigger == events.LEGACY_DOCUMENT_ADDED and run["claim_version"] >= claim.claim_version:
        return run
    previous = None
    if run and run["claim_version"] < claim.claim_version:
        # An approval already writing back is left to the write-back worker, which re-checks the live version.
        _supersede(conn, run, by=None, reason=f"claim_version {claim.claim_version}")
        previous, run = run, None
    if run is None:
        if trigger == events.LEGACY_DOCUMENT_ADDED:
            run = _start_run(conn, claim, wf.id, status="waiting_event", step="await_documents")
        else:
            run = _start_run(conn, claim, wf.id, status="pending", step=None)
        if previous:
            set_run(conn, previous["run_id"], superseded_by=run["run_id"])
        if trigger == events.LEGACY_DOCUMENT_ADDED:
            return run
    _execute(conn, run, claim, wf.id, trigger)
    return get_run(conn, run["run_id"])


def on_approved(conn: Connection, run_id: str | None) -> None:
    run = get_run(conn, run_id) if run_id else None
    if run and run["status"] in ACTIVE:
        set_run(conn, run_id, status="waiting_event", current_step="write_back")


def on_note_unconfirmed(conn: Connection, run_id: str | None) -> None:
    run = get_run(conn, run_id) if run_id else None
    if run and run["status"] in ACTIVE:
        set_run(conn, run_id, status="waiting_event", current_step="reconcile")


def on_note_appended(conn: Connection, run_id: str | None) -> None:
    run = get_run(conn, run_id) if run_id else None
    if run and run["status"] in ACTIVE:
        set_run(conn, run_id, status="completed", current_step="done")
        _revoke_tokens(conn, run_id, "completed")
