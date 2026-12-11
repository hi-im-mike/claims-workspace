"""Azure AI Foundry Agent Service definitions, one per persona, generated from the persona files.

The JSON is the create-agent request body (`POST {project_endpoint}/assistants`, or
`AIProjectClient.agents.create_agent(**definition)`). Instructions are the same `system_prompt` the gateway path
uses, so a Foundry-hosted persona behaves like the local one. Nothing here talks to Azure.
"""
from __future__ import annotations

import json
from pathlib import Path

from .personas import HERE, Persona, load_all, system_prompt

AGENTS_DIR = HERE / "foundry" / "agents"
TIER_DEPLOYMENTS = {"small": "tier-small", "medium": "tier-medium"}


def definition(persona: Persona) -> dict:
    return {
        "name": f"sim-{persona.id}",
        "description": persona.summary.strip()[:512],
        "model": TIER_DEPLOYMENTS[persona.tier],
        "instructions": system_prompt(persona),
        "temperature": persona.temperature,
        "response_format": {"type": "json_object"},
        "tools": [],
        "metadata": {
            "purpose": "claims-workbench-simulation",
            "persona_id": persona.id,
            "persona_version": persona.version,
            "kind": persona.kind,
            "role": persona.role,
            "channel": persona.channel,
            "tier": persona.tier,
            "fictional_data_only": "true",
        },
    }


def render(persona: Persona) -> str:
    return json.dumps(definition(persona), indent=2) + "\n"


def export(out: Path = AGENTS_DIR, root: Path | None = None) -> list[Path]:
    out.mkdir(parents=True, exist_ok=True)
    written = []
    for persona in load_all(root).values():
        path = out / f"{persona.id}.agent.json"
        path.write_text(render(persona))
        written.append(path)
    return written


def stale(out: Path = AGENTS_DIR, root: Path | None = None) -> list[str]:
    """Persona ids whose committed definition differs from the persona file."""
    return [p.id for p in load_all(root).values()
            if not (out / f"{p.id}.agent.json").exists() or (out / f"{p.id}.agent.json").read_text() != render(p)]
