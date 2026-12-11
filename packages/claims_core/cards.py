"""Product-line cards and runtime skills.

A card (product-lines/<id>/card.yaml) controls the flow for a line of business: which workflows it
offers, which tools the agent may call, which runtime skills shape prompts, which intake keywords
route to it. Skills use the SKILL.md format (YAML front matter + instructions).
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field

from .config import get_settings


class FactSpec(BaseModel):
    name: str
    type: str = "string"
    description: str = ""


class Workflow(BaseModel):
    id: str
    name: str
    description: str = ""
    skills: list[str] = Field(default_factory=list)
    tools: list[str] = Field(default_factory=list)
    prompt: str | None = None
    roles: list[str] = Field(default_factory=lambda: ["adjuster", "supervisor"])
    facts: list[FactSpec] = Field(default_factory=list)


class Card(BaseModel):
    id: str
    name: str
    tagline: str = ""
    accent: str = "#006e61"
    status: str = "scaffold"
    workflows: list[Workflow]
    intake_keywords: list[str] = Field(default_factory=list)
    rule_packs: list[str] = Field(default_factory=list)
    default_workflow: str | None = None


class Skill(BaseModel):
    name: str
    description: str
    instructions: str
    path: str


def _root() -> Path:
    return Path(get_settings().product_lines_dir)


def _parse_skill(path: Path) -> Skill:
    raw = path.read_text()
    meta: dict[str, Any] = {}
    body = raw
    if raw.startswith("---"):
        _, front, body = raw.split("---", 2)
        meta = yaml.safe_load(front) or {}
    return Skill(name=meta.get("name", path.parent.name), description=meta.get("description", ""),
                 instructions=body.strip(), path=str(path))


@lru_cache
def load_cards() -> dict[str, Card]:
    cards: dict[str, Card] = {}
    for card_file in sorted(_root().glob("*/card.yaml")):
        card = Card.model_validate(yaml.safe_load(card_file.read_text()))
        cards[card.id] = card
    return cards


def get_card(product_line: str) -> Card:
    cards = load_cards()
    if product_line not in cards:
        raise KeyError(f"no card for product line {product_line}")
    return cards[product_line]


def get_workflow(product_line: str, workflow_id: str | None = None) -> Workflow:
    card = get_card(product_line)
    wanted = workflow_id or card.default_workflow or card.workflows[0].id
    for wf in card.workflows:
        if wf.id == wanted:
            return wf
    raise KeyError(f"{product_line} has no workflow {wanted}")


@lru_cache
def load_skill(product_line: str, skill_name: str) -> Skill:
    path = _root() / product_line / "skills" / skill_name / "SKILL.md"
    if not path.exists():
        path = _root() / "_shared" / "skills" / skill_name / "SKILL.md"
    return _parse_skill(path)


def load_prompt(product_line: str, prompt_name: str) -> str:
    path = _root() / product_line / "prompts" / f"{prompt_name}.md"
    if not path.exists():
        path = _root() / "_shared" / "prompts" / f"{prompt_name}.md"
    return path.read_text()


def workflow_context(product_line: str, workflow_id: str | None = None) -> dict[str, Any]:
    """Everything the agent gets for the active card + task: skill text and the tool allowlist."""
    wf = get_workflow(product_line, workflow_id)
    skills = [load_skill(product_line, s) for s in wf.skills]
    return {
        "product_line": product_line,
        "workflow": wf.id,
        "workflow_name": wf.name,
        "tools": wf.tools,
        "facts": [f.model_dump() for f in wf.facts],
        "skills": [{"name": s.name, "description": s.description} for s in skills],
        "instructions": "\n\n".join(f"## Skill: {s.name}\n{s.instructions}" for s in skills),
        "prompt": load_prompt(product_line, wf.prompt) if wf.prompt else "",
    }
