"""The rules-authoring assistant: a bounded, offline drafting step on tier-large.

1. Gather context only through the `rules-authoring` tools: the latest published pack, mappers, fixtures,
   allowlisted sources and the gate's current coverage gaps.
2. Ask the model (tier `large`, or the offline stub) for a draft change set as JSON.
3. Run the deterministic gate. If it fails, give the model the errors once more (at most two attempts).
4. Save the draft for human review. Submitting it as a change set is a separate, human step.
"""
from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field, ValidationError

from claims_adapters import factory

from ..config import get_settings
from ..ports import ChatMessage, Principal
from . import tools
from .tokens import verify as verify_token
from .tokens import mint

MAX_ATTEMPTS = 2
FIXTURE_NAME = re.compile(r"^[a-z0-9_.-]+\.json$")


class AuthoringRequest(BaseModel):
    product_line: str
    text: str = Field(min_length=10, max_length=4000)
    source_urls: list[str] = Field(default_factory=list, max_length=10)
    effective_from: date | None = None


class MapperChange(BaseModel):
    workflow: str
    mapper: dict[str, Any]


class DraftOutput(BaseModel):
    status: Literal["drafted", "needs_engineer"]
    title: str
    changelog: list[str] = Field(default_factory=list)
    pack: dict[str, Any] | None = None
    mapper: MapperChange | None = None
    fixtures: dict[str, list[dict[str, Any]]] = Field(default_factory=dict)
    acknowledged_overrides: list[str] = Field(default_factory=list)
    citations: list[dict[str, Any]] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list)
    explanation: str = ""


def _prompt() -> str:
    path = Path(get_settings().product_lines_dir) / "_shared" / "prompts" / "rules_authoring.md"
    return path.read_text() if path.exists() else "Draft a rule-pack change set as JSON."


def _yaml(data: Any) -> str:
    return yaml.safe_dump(data, sort_keys=False, default_flow_style=None, width=120, allow_unicode=True)


def files_for(out: DraftOutput, product_line: str, pack_path: str, existing_fixtures: dict[str, list]) -> dict[str, str]:
    files: dict[str, str] = {}
    if out.pack:
        files[pack_path] = _yaml(out.pack)
    if out.mapper:
        files[f"product-lines/{product_line}/workflows/{out.mapper.workflow}/mapper.yaml"] = _yaml(out.mapper.mapper)
    for name, items in out.fixtures.items():
        if not FIXTURE_NAME.match(name):
            raise ValueError(f"fixture file name {name!r} is not allowed")
        merged = {fx["name"]: fx for fx in existing_fixtures.get(name, [])}
        merged.update({fx["name"]: fx for fx in items})
        files[f"services/rules/contract/fixtures/{name}"] = json.dumps(list(merged.values()), indent=2) + "\n"
    return files


def draft(request: AuthoringRequest, principal: Principal) -> dict[str, Any]:
    token = verify_token(mint(subject=principal.subject, allowed_tools=tools.AGENT_TOOLS))

    def call(name: str, **args: Any) -> Any:
        return tools.call(name, token, args)

    pl = request.product_line
    pack = call("get_rule_pack", product_line=pl)
    versions = [p["pack_version"] for p in call("list_rule_packs") if p["product_line"] == pl]
    fixture_files = call("list_fixtures", product_line=pl)
    existing = {}
    for f in fixture_files:
        existing[f["file"]] = json.loads((tools.fixtures_dir() / f["file"]).read_text())
    sources = [call("fetch_source", url=u) for u in request.source_urls]
    baseline_pack = {**pack["compact"], "pack_version": f"{pack['pack_version']}-baseline"}
    baseline = call("run_gate", product_line=pl, files={pack["path"]: _yaml(baseline_pack)})
    gaps = [f["message"] for f in baseline["findings"] if f["check"] == "coverage"]

    context: dict[str, Any] = {
        "request": {"text": request.text, "source_urls": request.source_urls,
                    "effective_from": request.effective_from.isoformat() if request.effective_from else None},
        "product_line": pl, "pack": pack, "published_versions": versions, "mappers": call("get_mapper", product_line=pl),
        "fixtures": fixture_files, "sources": [{k: s[k] for k in ("url", "title", "text")} for s in sources],
        "coverage_gaps": gaps, "previous_gate": None,
    }
    model = factory.chat_model()
    messages = [ChatMessage(role="system", content=_prompt())]
    schema = DraftOutput.model_json_schema()
    attempts: list[dict[str, Any]] = []
    out: DraftOutput | None = None
    files: dict[str, str] = {}
    gate: dict[str, Any] | None = None
    status = "invalid_output"
    for attempt in range(1, MAX_ATTEMPTS + 1):
        messages.append(ChatMessage(role="user", content=json.dumps(context, default=str)))
        raw = model.complete(messages, task="draft_rule_change", tier="large", json_schema=schema, context=context)
        messages.append(ChatMessage(role="assistant", content=raw))
        try:
            out = DraftOutput.model_validate_json(raw)
            files = files_for(out, pl, pack["path"], existing)
        except (ValidationError, ValueError) as exc:
            attempts.append({"attempt": attempt, "result": "invalid_output", "error": str(exc)[:500]})
            context["previous_gate"] = {"findings": [{"severity": "error", "check": "output", "message": str(exc)[:500]}]}
            continue
        if out.status == "needs_engineer" or not files:
            status = "needs_engineer"
            attempts.append({"attempt": attempt, "result": "needs_engineer"})
            break
        gate = call("run_gate", product_line=pl, files=files, acknowledged_overrides=out.acknowledged_overrides)
        attempts.append({"attempt": attempt, "result": "gate_passed" if gate["passed"] else "gate_failed",
                         "errors": sum(c["errors"] for c in gate["checks"].values())})
        status = "drafted" if gate["passed"] else "gate_failed"
        if gate["passed"]:
            break
        context["previous_gate"] = {"findings": [f for f in gate["findings"] if f["severity"] == "error"]}

    record = {
        "product_line": pl, "title": out.title if out else f"Draft for: {request.text[:80]}", "status": status,
        "request": context["request"], "requested_by": {"subject": principal.subject, "name": principal.name,
                                                        "role": principal.role},
        "files": files, "acknowledged_overrides": out.acknowledged_overrides if out else [],
        "changelog": out.changelog if out else [], "citations": out.citations if out else [],
        "gaps": list(dict.fromkeys((out.gaps if out else []) + ([] if out else gaps))),
        "explanation": out.explanation if out else "",
        "ai": {"generated": True, "tier": "large", "provider": factory.ai_mode(), "task": "draft_rule_change",
               "attempts": attempts},
        "gate": gate,
    }
    saved = call("write_draft", draft=record)
    return {**record, **saved}
