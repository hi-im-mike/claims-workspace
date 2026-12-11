"""Product-line cards: a YAML definition plus a sandboxed single-file widget template.

Layout under PRODUCT_LINES_DIR:

    <lob>/card.yaml                              product-line tile, intake keywords, tool/action/CSP ceiling
    <lob>/workflows/<wf>/card.yaml               workflow card: steps, skills, mapper, rules, checkpoints, widget
    <lob>/workflows/<wf>/overlays/*.yaml         jurisdiction overlays (state, county, city), most specific wins
    <lob>/workflows/<wf>/mapper.yaml             declarative fact-to-rule-input mapper (claims_core.mappers)
    _shared/widgets/<name>/widget.html           widget templates (static, no claim data)
    _schema/*.schema.json                        JSON Schema exported from the models below

Overlays may narrow tools, actions, security policy and budget, change `widget.params` at any layer,
and override `widget.template` only at state level. The resolved card hashes to `card_sha`, which
includes the widget template, view schema, mapper, skill and prompt hashes, so the widget an adjuster
approved through is auditable. Validation lives in `claims_core.card_lint`.
"""
from __future__ import annotations

import copy
import hashlib
import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

from . import skills as skill_registry
from .config import get_settings

ROLES = ("adjuster", "supervisor", "department_head", "compliance", "platform")
TIERS = ("small", "medium", "large")
LAYOUTS = ("hero", "article", "form", "list")
DISPLAY_MODES = ("inline", "fullscreen")
CHECKPOINTS = ("intake_match", "fact_review", "note_approval", "escalation")
CSP_KEYS = ("connectDomains", "resourceDomains", "frameDomains", "baseUriDomains")

# Every action a widget may request through tools/call. Read-only actions are the only ones a
# Teams audience may use (section 6.7: Teams is read-only in v1).
ACTIONS = {
    "card.get_view": "read",
    "card.expand": "read",
    "card.open_in_workbench": "read",
    "card.open_document": "read",
    "review.confirm_fact": "write",
    "review.edit_fact": "write",
    "review.request_evidence": "write",
    "review.edit_draft": "write",
    "review.approve_note": "approval",
    "intake.confirm_match": "write",
}


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class FactSpec(_Strict):
    name: str
    type: Literal["string", "date", "boolean", "number"] = "string"
    description: str = ""
    label: str = ""


class SecurityPolicy(_Strict):
    connectDomains: list[str] = Field(default_factory=list)
    resourceDomains: list[str] = Field(default_factory=list)
    frameDomains: list[str] = Field(default_factory=list)
    baseUriDomains: list[str] = Field(default_factory=list)


class Ceiling(_Strict):
    tools: list[str] = Field(default_factory=list)
    actions: list[str] = Field(default_factory=list)
    security_policy: SecurityPolicy = Field(default_factory=SecurityPolicy)


class Jurisdiction(_Strict):
    state: str | None = None
    county: str | None = None
    city: str | None = None

    def specificity(self) -> int:
        return sum(1 for v in (self.state, self.county, self.city) if v)

    def matches(self, jurisdiction: dict[str, Any]) -> bool:
        return all(getattr(self, k) is None or getattr(self, k) == jurisdiction.get(k) for k in ("state", "county", "city"))


class Step(_Strict):
    id: str
    kind: Literal["agent", "code"] = "agent"
    skill: str | None = None
    tier: Literal["small", "medium", "large"] | None = None
    prompt: str | None = None
    tools: list[str] = Field(default_factory=list)


class Budget(_Strict):
    max_model_calls: int = 12
    max_tokens: int = 80000


class RulesRef(_Strict):
    pack: str
    version: str = "published"


class Audience(_Strict):
    enabled: bool = True
    view: Literal["full", "summary"] = "full"
    roles: list[str] = Field(default_factory=list)
    actions: list[str] | None = None


class Widget(_Strict):
    template: str
    view_schema: str
    params: dict[str, Any] = Field(default_factory=dict)
    layout: Literal["hero", "article", "form", "list"] = "list"
    display_modes: list[Literal["inline", "fullscreen"]] = Field(default_factory=lambda: ["inline", "fullscreen"])
    actions: list[str] = Field(default_factory=list)
    primary_actions: dict[str, list[str]] = Field(default_factory=dict)
    confirm: list[str] = Field(default_factory=list)
    action_roles: dict[str, list[str]] = Field(default_factory=dict)
    security_policy: SecurityPolicy = Field(default_factory=SecurityPolicy)
    audiences: dict[Literal["workbench", "teams"], Audience] = Field(default_factory=dict)


class WorkflowCard(_Strict):
    id: str
    product_line: str
    workflow: str
    name: str
    description: str = ""
    applies_to: Jurisdiction = Field(default_factory=Jurisdiction)
    mapper: str | None = None
    rules: RulesRef
    prompt: str | None = None
    facts: list[FactSpec] = Field(default_factory=list)
    steps: list[Step]
    checkpoints: list[str] = Field(default_factory=list)
    budget: Budget = Field(default_factory=Budget)
    roles: list[str] = Field(default_factory=lambda: ["adjuster", "supervisor"])
    widget: Widget


class Overlay(_Strict):
    applies_to: Jurisdiction
    name: str | None = None
    description: str | None = None
    steps: list[dict[str, Any]] = Field(default_factory=list)
    budget: dict[str, int] = Field(default_factory=dict)
    widget: dict[str, Any] = Field(default_factory=dict)


class ProductLine(_Strict):
    id: str
    name: str
    tagline: str = ""
    accent: str = "#006e61"
    status: Literal["live", "pilot", "scaffold"] = "scaffold"
    default_workflow: str | None = None
    workflows: list[str]
    intake_keywords: list[str] = Field(default_factory=list)
    rule_packs: list[str] = Field(default_factory=list)
    ceiling: Ceiling = Field(default_factory=Ceiling)


Card = ProductLine


class Workflow(BaseModel):
    """Flat view of a resolved card, the shape the review workflow and extractor consume."""
    id: str
    name: str
    description: str = ""
    skills: list[str] = Field(default_factory=list)
    tools: list[str] = Field(default_factory=list)
    prompt: str | None = None
    roles: list[str] = Field(default_factory=list)
    facts: list[FactSpec] = Field(default_factory=list)
    card_id: str = ""
    card_sha: str = ""


class ResolvedCard(BaseModel):
    card: WorkflowCard
    overlays: list[str]
    jurisdiction: dict[str, Any]
    widget_sha: str
    view_schema_sha: str
    mapper_sha: str | None
    skill_shas: dict[str, str]
    card_sha: str

    @property
    def card_id(self) -> str:
        return self.card.id

    def csp(self) -> str:
        return csp_header(self.card.widget.security_policy)


def root() -> Path:
    return Path(get_settings().product_lines_dir)


def asset_path(ref: str) -> Path:
    return root() / ref


def _yaml(path: Path) -> dict[str, Any]:
    return yaml.safe_load(path.read_text()) or {}


def _sha_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical_sha(value: Any) -> str:
    return _sha_bytes(json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode())


def card_dir(product_line: str, workflow: str) -> Path:
    return root() / product_line / "workflows" / workflow


@lru_cache
def load_cards() -> dict[str, ProductLine]:
    cards: dict[str, ProductLine] = {}
    for path in sorted(root().glob("*/card.yaml")):
        if path.parent.name.startswith("_"):
            continue
        card = ProductLine.model_validate(_yaml(path))
        cards[card.id] = card
    return cards


def get_card(product_line: str) -> ProductLine:
    cards = load_cards()
    if product_line not in cards:
        raise KeyError(f"no card for product line {product_line}")
    return cards[product_line]


@lru_cache
def load_workflow_card(product_line: str, workflow: str) -> WorkflowCard:
    path = card_dir(product_line, workflow) / "card.yaml"
    if not path.exists():
        raise KeyError(f"{product_line} has no workflow card {workflow}")
    return WorkflowCard.model_validate(_yaml(path))


@lru_cache
def load_overlays(product_line: str, workflow: str) -> tuple[tuple[str, Overlay], ...]:
    found = []
    for path in sorted((card_dir(product_line, workflow) / "overlays").glob("*.yaml")):
        found.append((path.stem, Overlay.model_validate(_yaml(path))))
    return tuple(sorted(found, key=lambda item: item[1].applies_to.specificity()))


def _merge(base: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(base)
    for key, value in patch.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


def apply_overlay(card: dict[str, Any], overlay: Overlay) -> dict[str, Any]:
    """Merge one overlay into a card dict. Steps merge by id; an overlay cannot add steps."""
    out = copy.deepcopy(card)
    for key in ("name", "description"):
        if getattr(overlay, key) is not None:
            out[key] = getattr(overlay, key)
    if overlay.budget:
        out["budget"] = {**out.get("budget", {}), **overlay.budget}
    if overlay.widget:
        out["widget"] = _merge(out["widget"], overlay.widget)
    by_id = {s["id"]: s for s in out["steps"]}
    for patch in overlay.steps:
        if patch.get("id") in by_id:
            by_id[patch["id"]].update({k: v for k, v in patch.items() if k != "id"})
    out["applies_to"] = overlay.applies_to.model_dump(exclude_none=True)
    return out


def _jurisdiction_key(jurisdiction: dict[str, Any] | None) -> tuple[str | None, str | None, str | None]:
    j = jurisdiction or {}
    return (j.get("state"), j.get("county"), j.get("city"))


def resolve(product_line: str, workflow: str | None = None, jurisdiction: dict[str, Any] | None = None) -> ResolvedCard:
    pl = get_card(product_line)
    wanted = workflow or pl.default_workflow or pl.workflows[0]
    if wanted not in pl.workflows:
        raise KeyError(f"{product_line} has no workflow {wanted}")
    return _resolve(product_line, wanted, _jurisdiction_key(jurisdiction))


@lru_cache
def _resolve(product_line: str, workflow: str, key: tuple[str | None, str | None, str | None]) -> ResolvedCard:
    jurisdiction = {k: v for k, v in zip(("state", "county", "city"), key) if v}
    base = load_workflow_card(product_line, workflow)
    data = base.model_dump(mode="json")
    applied = []
    for name, overlay in load_overlays(product_line, workflow):
        if overlay.applies_to.matches(jurisdiction):
            data = apply_overlay(data, overlay)
            applied.append(name)
    card = WorkflowCard.model_validate(data)
    widget_sha = _sha_bytes(asset_path(card.widget.template).read_bytes())
    view_schema_sha = _sha_bytes(asset_path(card.widget.view_schema).read_bytes())
    mapper_file = card_dir(product_line, workflow) / "mapper.yaml"
    mapper_sha = _sha_bytes(mapper_file.read_bytes()) if mapper_file.exists() else None
    refs = [s.skill for s in card.steps if s.skill] + [p for p in [card.prompt] + [s.prompt for s in card.steps] if p]
    shas = {}
    for ref in refs:
        if ref in shas:
            continue
        item = skill_registry.resolve_ref(product_line, ref)
        shas[ref] = item.sha256
    card_sha = canonical_sha({"card": card.model_dump(mode="json"), "widget_sha": widget_sha,
                              "view_schema_sha": view_schema_sha, "mapper_sha": mapper_sha, "skills": shas})
    return ResolvedCard(card=card, overlays=applied, jurisdiction=jurisdiction, widget_sha=widget_sha,
                        view_schema_sha=view_schema_sha, mapper_sha=mapper_sha, skill_shas=shas, card_sha=card_sha)


def _flat(resolved: ResolvedCard) -> Workflow:
    card = resolved.card
    skills: list[str] = []
    tools: list[str] = []
    for step in card.steps:
        if step.skill:
            name = skill_registry.parse_ref(step.skill)[0]
            if name not in skills:
                skills.append(name)
        tools.extend(t for t in step.tools if t not in tools)
    prompt = skill_registry.parse_ref(card.prompt)[0] if card.prompt else None
    return Workflow(id=card.workflow, name=card.name, description=card.description, skills=skills, tools=tools,
                    prompt=prompt, roles=card.roles, facts=card.facts, card_id=card.id, card_sha=resolved.card_sha)


def get_workflow(product_line: str, workflow_id: str | None = None,
                 jurisdiction: dict[str, Any] | None = None) -> Workflow:
    return _flat(resolve(product_line, workflow_id, jurisdiction))


def load_skill(product_line: str, skill_name: str) -> skill_registry.Skill:
    return skill_registry.get_skill(product_line, skill_name)


def load_prompt(product_line: str, prompt_name: str) -> str:
    return skill_registry.get_prompt(product_line, prompt_name).text


def workflow_context(product_line: str, workflow_id: str | None = None,
                     jurisdiction: dict[str, Any] | None = None) -> dict[str, Any]:
    """Everything the agent gets for the active card + task: skill text and the tool allowlist."""
    resolved = resolve(product_line, workflow_id, jurisdiction)
    wf = _flat(resolved)
    skills = [load_skill(product_line, s) for s in wf.skills]
    return {
        "product_line": product_line,
        "workflow": wf.id,
        "workflow_name": wf.name,
        "card_id": resolved.card_id,
        "card_sha": resolved.card_sha,
        "tools": wf.tools,
        "facts": [f.model_dump() for f in wf.facts],
        "skills": [{"name": s.name, "version": s.version, "description": s.description} for s in skills],
        "instructions": "\n\n".join(f"## Skill: {s.name}\n{s.instructions}" for s in skills),
        "prompt": load_prompt(product_line, wf.prompt) if wf.prompt else "",
    }


def csp_header(policy: SecurityPolicy) -> str:
    """Per-widget CSP response header (plan section 6.4), from the four Teams security-policy lists."""
    def src(values: list[str], *base: str) -> str:
        items = [*base, *values]
        return " ".join(items) if items else "'none'"
    return "; ".join([
        "default-src 'none'",
        "script-src 'unsafe-inline'",
        "style-src 'unsafe-inline'",
        f"img-src {src(policy.resourceDomains, 'data:')}",
        f"font-src {src(policy.resourceDomains)}",
        f"connect-src {src(policy.connectDomains)}",
        f"frame-src {src(policy.frameDomains)}",
        f"base-uri {src(policy.baseUriDomains)}",
        "form-action 'none'",
    ])


def widget_html(resolved: ResolvedCard) -> str:
    return asset_path(resolved.card.widget.template).read_text()


def describe(resolved: ResolvedCard, audience: str = "workbench") -> dict[str, Any]:
    """The card host's view of a resolved card: what to load, how to sandbox it, what it may call."""
    widget = resolved.card.widget
    aud = widget.audiences.get(audience)  # type: ignore[call-overload]
    actions = widget.actions if aud is None or aud.actions is None else aud.actions
    return {
        "card_id": resolved.card_id, "card_sha": resolved.card_sha, "widget_sha": resolved.widget_sha,
        "product_line": resolved.card.product_line, "workflow": resolved.card.workflow,
        "overlays": resolved.overlays, "jurisdiction": resolved.jurisdiction,
        "resource_uri": f"ui://claims/cards/{resolved.card_id}", "mime_type": "text/html;profile=mcp-app",
        "audience": audience, "enabled": bool(aud and aud.enabled), "view": aud.view if aud else None,
        "roles": aud.roles if aud else [], "actions": actions,
        "primary_actions": {m: [a for a in p if a in actions] for m, p in widget.primary_actions.items()},
        "confirm": [a for a in widget.confirm if a in actions], "action_roles": widget.action_roles,
        "params": widget.params, "layout": widget.layout, "display_modes": widget.display_modes,
        "security_policy": widget.security_policy.model_dump(), "csp": resolved.csp(),
    }


def record_version(conn: Any, resolved: ResolvedCard) -> str:
    """Store the resolved card under its card_sha (idempotent) so a run that pins card_sha stays auditable."""
    from sqlalchemy import text
    conn.execute(text("""
        insert into card_versions (card_sha, card_id, product_line, workflow, jurisdiction, overlays, widget_sha,
                                   view_schema_sha, mapper_sha, skill_shas, resolved)
        values (:sha, :cid, :pl, :wf, cast(:j as jsonb), cast(:o as jsonb), :wsha, :vsha, :msha, cast(:s as jsonb),
                cast(:r as jsonb))
        on conflict (card_sha) do nothing
    """), {"sha": resolved.card_sha, "cid": resolved.card_id, "pl": resolved.card.product_line,
           "wf": resolved.card.workflow, "j": json.dumps(resolved.jurisdiction), "o": json.dumps(resolved.overlays),
           "wsha": resolved.widget_sha, "vsha": resolved.view_schema_sha, "msha": resolved.mapper_sha,
           "s": json.dumps(resolved.skill_shas), "r": json.dumps(resolved.card.model_dump(mode="json"))})
    return resolved.card_sha


def json_schemas() -> dict[str, dict[str, Any]]:
    return {
        "product-line.schema.json": ProductLine.model_json_schema(),
        "card.schema.json": WorkflowCard.model_json_schema(),
        "overlay.schema.json": Overlay.model_json_schema(),
    }


def clear_caches() -> None:
    for fn in (load_cards, load_workflow_card, load_overlays, _resolve):
        fn.cache_clear()
    skill_registry.clear_caches()
