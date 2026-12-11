"""Drive personas through intake and the workbench. Each event is one JSON-serializable transcript record."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Iterator

from .brain import Brain
from .channels import WorkbenchClient
from .personas import Cast, Persona, resolve


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def context(cast: Cast, seat: str, persona: Persona) -> dict[str, str]:
    return {"claim_id": cast.claim_id, "seat": seat, "name": persona.identity.name,
            "organization": persona.identity.organization, **cast.vars}


def run_external(persona: Persona, seat: str, cast: Cast, brain: Brain, transport, run_id: str,
                 turns: int) -> Iterator[dict[str, Any]]:
    ctx, history = context(cast, seat, persona), []
    for turn in range(turns):
        reply = brain.speak(persona, turn, ctx, history)
        record = {"at": _now(), "run_id": run_id, "seat": seat, "persona": persona.ref, "kind": "external",
                  "channel": persona.channel, "turn": turn, "ai": brain.mode}
        if reply.get("silent"):
            yield {**record, "event": "silent"}
            continue
        msg = transport.build(sender=persona.identity.email, sender_name=persona.identity.name, channel=persona.channel,
                              subject=reply["subject"], body=reply["body"], persona_ref=persona.ref, run_id=run_id)
        receipt = transport.send(msg)
        history.append({"from": persona.identity.name, "subject": msg["Subject"], "body": reply["body"]})
        yield {**record, "event": "sent", "subject": msg["Subject"], "body": reply["body"], **receipt}


def run_internal(persona: Persona, seat: str, cast: Cast, brain: Brain, workbench: WorkbenchClient,
                 run_id: str) -> Iterator[dict[str, Any]]:
    review = persona.review
    tools = sorted(set(review.tools) | ({"search_claim_evidence"} if review.evidence_queries else set()))
    token = workbench.run_token(cast.claim_id, tools, f"sim-{persona.id}")
    observations: dict[str, Any] = {}
    for name in review.tools:
        if name != "search_claim_evidence":
            observations[name] = workbench.tool(token, name)
    for query in review.evidence_queries:
        observations[f"search:{query}"] = workbench.tool(token, "search_claim_evidence", {"query": query, "k": 3})
    decision = brain.decide(persona, context(cast, seat, persona), observations)
    yield {"at": _now(), "run_id": run_id, "seat": seat, "persona": persona.ref, "kind": "internal",
           "channel": persona.channel, "ai": brain.mode, "event": "decision", "claim_id": cast.claim_id,
           "tools_called": list(observations), **decision}


def run_cast(cast: Cast, brain: Brain, *, transport, workbench: WorkbenchClient | None, turns: int = 1,
             seats: list[str] | None = None, run_id: str | None = None) -> Iterator[dict[str, Any]]:
    """External seats first (they create intake), then internal seats (they review what landed)."""
    run_id = run_id or f"sim-{uuid.uuid4().hex[:10]}"
    chosen = [(seat, resolve(ref)) for seat, ref in cast.seats.items() if not seats or seat in seats]
    for seat, persona in sorted(chosen, key=lambda sp: sp[1].kind != "external"):
        if persona.kind == "external":
            yield from run_external(persona, seat, cast, brain, transport, run_id, turns)
        elif workbench is None:
            yield {"at": _now(), "run_id": run_id, "seat": seat, "persona": persona.ref, "event": "skipped",
                   "reason": "no workbench API (dry run)"}
        else:
            yield from run_internal(persona, seat, cast, brain, workbench, run_id)
