"""What a persona says or decides on a turn.

`offline` (default) is deterministic: scripted messages for external parties and a small rule policy for internal
staff, so runs are repeatable with no credentials. `gateway` asks the platform AI gateway at the persona's tier
(tier-small / tier-medium) with the same system prompt the Foundry agent definitions carry.
"""
from __future__ import annotations

import json
from typing import Any, Protocol

from .personas import Persona, system_prompt


class Brain(Protocol):
    mode: str

    def speak(self, persona: Persona, turn: int, ctx: dict[str, str], history: list[dict]) -> dict[str, Any]: ...

    def decide(self, persona: Persona, ctx: dict[str, str], observations: dict[str, Any]) -> dict[str, Any]: ...


class _Vars(dict):
    def __missing__(self, key: str) -> str:
        return "{" + key + "}"


def render(template: str, ctx: dict[str, str]) -> str:
    return template.format_map(_Vars(ctx)).strip()


def signals(observations: dict[str, Any]) -> dict[str, Any]:
    obligations = observations.get("get_obligations") or []
    blockers = sorted({b for o in obligations for b in (o.get("blockers") or [])})
    needs = sorted({n for o in obligations for n in (o.get("needs") or [])})
    due = next((o.get("first_payment_due") for o in obligations if o.get("first_payment_due")), None)
    hits = sum(len(v or []) for k, v in observations.items() if k.startswith("search:"))
    return {
        "due_date": bool(due), "due": due or "not set",
        "no_blockers": not blockers, "blockers": blockers,
        "no_needs": not needs, "needs": needs,
        "not_provisional": bool(obligations) and not any(o.get("provisional") for o in obligations),
        "evidence_found": hits > 0, "evidence_hits": hits,
    }


class OfflineBrain:
    mode = "offline"

    def speak(self, persona, turn, ctx, history):
        script = persona.offline.messages[turn % len(persona.offline.messages)]
        if script.silent:
            return {"silent": True, "subject": "", "body": ""}
        return {"silent": False, "subject": render(script.subject, ctx), "body": render(script.body, ctx)}

    def decide(self, persona, ctx, observations):
        s = signals(observations)
        gaps = [name for name in persona.review.approve_requires if not s[name]]
        decision = persona.review.on_gap if gaps else "approve"
        detail = {**ctx, "due": s["due"], "gaps": ", ".join(g.replace("_", " ") for g in gaps) or "none",
                  "blockers": ", ".join(s["blockers"]) or "none", "needs": ", ".join(s["needs"]) or "none"}
        return {"decision": decision,
                "rationale": f"required {persona.review.approve_requires}; unmet {gaps or 'none'}",
                "note": render(persona.offline.notes[decision], detail)}


class GatewayBrain:
    """Calls the platform AI gateway. Requires AI_PROVIDER=foundry and FOUNDRY_* settings."""
    mode = "gateway"

    def __init__(self, chat=None):
        if chat is None:
            from claims_adapters import factory
            from claims_adapters.ai.offline import OfflineChat

            chat = factory.chat_model()
            if isinstance(chat, OfflineChat):
                raise RuntimeError("--ai gateway needs AI_PROVIDER=foundry and FOUNDRY_ENDPOINT; use --ai offline")
        self.chat = chat

    def _ask(self, persona: Persona, payload: dict[str, Any], schema: dict[str, Any]) -> dict[str, Any]:
        from claims_core.ports import ChatMessage

        raw = self.chat.complete(
            [ChatMessage(role="system", content=system_prompt(persona)),
             ChatMessage(role="user", content=json.dumps(payload, default=str))],
            task="persona_turn", tier=persona.tier, json_schema=schema, context=payload)
        out = json.loads(raw)
        missing = [k for k in schema["required"] if k not in out]
        if missing:
            raise ValueError(f"{persona.id}: gateway reply missing {missing}")
        return out

    def speak(self, persona, turn, ctx, history):
        schema = {"type": "object", "required": ["silent", "subject", "body"],
                  "properties": {"silent": {"type": "boolean"}, "subject": {"type": "string"}, "body": {"type": "string"}}}
        return self._ask(persona, {"turn": turn, "situation": ctx, "previous_messages": history[-6:]}, schema)

    def decide(self, persona, ctx, observations):
        schema = {"type": "object", "required": ["decision", "rationale", "note"],
                  "properties": {"decision": {"enum": ["approve", "request_info", "escalate"]},
                                 "rationale": {"type": "string"}, "note": {"type": "string"}}}
        out = self._ask(persona, {"situation": ctx, "observations": observations, "signals": signals(observations)}, schema)
        if out["decision"] not in ("approve", "request_info", "escalate"):
            raise ValueError(f"{persona.id}: unknown decision {out['decision']!r}")
        return out


def make(mode: str) -> Brain:
    if mode == "offline":
        return OfflineBrain()
    if mode == "gateway":
        return GatewayBrain()
    raise ValueError(f"unknown --ai mode {mode}")
