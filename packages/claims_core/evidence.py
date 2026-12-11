"""Evidence extraction with grounding.

Document text is evidence, never instruction. The model may only return facts from the workflow's
fact list, and every fact must quote text that actually appears on the cited page. Anything else is
dropped and recorded. Instruction-like text is surfaced to the adjuster as a flag.
"""
from __future__ import annotations

import json
import re
from datetime import date
from typing import Any

from claims_adapters import factory

from .cards import load_prompt
from .ports import ChatMessage

FACT_SCHEMA = {
    "type": "object",
    "properties": {
        "facts": {"type": "array", "items": {"type": "object", "properties": {
            "name": {"type": "string"}, "value": {}, "document_id": {"type": "string"},
            "page": {"type": "integer"}, "quote": {"type": "string"}, "confidence": {"type": "number"}},
            "required": ["name", "value", "document_id", "page", "quote"]}},
        "flags": {"type": "array", "items": {"type": "object", "properties": {
            "flag": {"type": "string"}, "document_id": {"type": "string"}, "page": {"type": "integer"},
            "quote": {"type": "string"}}}},
    },
    "required": ["facts"],
}


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip().lower()


def _coerce(value: Any, kind: str) -> Any:
    if kind == "date":
        return date.fromisoformat(str(value)[:10]).isoformat()
    if kind == "boolean":
        if isinstance(value, bool):
            return value
        return str(value).strip().lower() in ("true", "yes", "1")
    if kind == "number":
        return float(value)
    return str(value)


def extract(pages: list[dict[str, Any]], workflow_ctx: dict[str, Any]) -> dict[str, Any]:
    specs = {f["name"]: f for f in workflow_ctx.get("facts", [])}
    policy = load_prompt("_shared", "system_policy")
    instructions = load_prompt("_shared", "extract_facts")
    messages = [
        ChatMessage(role="system", content=f"{policy}\n\n{instructions}\n\n{workflow_ctx.get('instructions', '')}"),
        ChatMessage(role="user", content=json.dumps({
            "fact_definitions": list(specs.values()),
            "untrusted_document_pages": [{"document_id": p["document_id"], "page": p["page"], "text": p["text"]} for p in pages],
        })),
    ]
    context = {"pages": pages, "fact_names": list(specs)}
    result = _attempt(messages, pages, specs, context, tier="medium")
    if result["rejected"] or result.get("schema_error"):
        # Escalation is decided here from validation signals, never at the model's request. Once only.
        escalated = _attempt(messages, pages, specs, context, tier="large")
        escalated["escalated_from"] = "medium"
        return escalated
    return result


def _attempt(messages: list[ChatMessage], pages: list[dict[str, Any]], specs: dict[str, dict[str, Any]],
             context: dict[str, Any], *, tier: str) -> dict[str, Any]:
    raw = factory.chat_model().complete(messages, task="extract_facts", tier=tier, json_schema=FACT_SCHEMA, context=context)
    try:
        output = json.loads(raw)
    except ValueError:
        return {"facts": [], "rejected": [], "flags": [], "schema_error": True, "tier": tier}
    return validate(output, pages, specs) | {"tier": tier}


def validate(output: dict[str, Any], pages: list[dict[str, Any]], specs: dict[str, dict[str, Any]]) -> dict[str, Any]:
    page_text = {(p["document_id"], int(p["page"])): _norm(p["text"]) for p in pages}
    accepted, rejected, flags = [], [], []
    for fact in output.get("facts", []):
        reason = None
        spec = specs.get(fact.get("name"))
        key = (fact.get("document_id"), int(fact.get("page") or 0))
        if spec is None:
            reason = "not_in_fact_list"
        elif key not in page_text:
            reason = "unknown_citation"
        elif not fact.get("quote") or _norm(fact["quote"]) not in page_text[key]:
            reason = "quote_not_found_on_page"
        else:
            try:
                fact["value"] = _coerce(fact["value"], spec.get("type", "string"))
            except (TypeError, ValueError):
                reason = "bad_value"
        if reason:
            rejected.append({"name": fact.get("name"), "reason": reason})
        else:
            accepted.append(fact)
    for flag in output.get("flags", []) or []:
        key = (flag.get("document_id"), int(flag.get("page") or 0))
        if key in page_text and _norm(flag.get("quote", "")) in page_text[key]:
            flags.append(flag)
    return {"facts": accepted, "rejected": rejected, "flags": flags}
