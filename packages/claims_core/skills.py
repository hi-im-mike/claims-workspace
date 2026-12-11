"""Runtime skills and prompts registry.

Skills are SKILL.md files (YAML front matter + instructions) under `<lob>/skills/<name>/` or
`_shared/skills/<name>/`; prompts are Markdown under `<lob>/prompts/` or `_shared/prompts/`, with
optional front matter. Product-line entries shadow shared ones. Cards pin them as `name@version`.

Skill front matter:

    name, version, description
    task: extract_facts | draft_note | classify_intake   the model task the skill shapes
    tier: small | medium | large                         default tier for steps using it
    tools: [...]                                         the most a step using this skill may call
    output_schema: <path under product-lines>            JSON Schema the model output must satisfy
    fixtures: eval fixtures in <skill dir>/fixtures/*.yaml (input + expected output, run on the stub)
"""
from __future__ import annotations

import hashlib
import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field

from .config import get_settings

TASKS = ("extract_facts", "draft_note", "classify_intake")


class SkillError(KeyError):
    pass


class Skill(BaseModel):
    name: str
    version: int = 1
    description: str
    task: Literal["extract_facts", "draft_note", "classify_intake"] | None = None
    tier: Literal["small", "medium", "large"] | None = None
    tools: list[str] = Field(default_factory=list)
    output_schema: str | None = None
    instructions: str
    path: str
    scope: str
    sha256: str
    fixtures: list[str] = Field(default_factory=list)

    @property
    def ref(self) -> str:
        return f"{self.name}@{self.version}"


class Prompt(BaseModel):
    name: str
    version: int = 1
    description: str = ""
    text: str
    path: str
    scope: str
    sha256: str

    @property
    def ref(self) -> str:
        return f"{self.name}@{self.version}"


def _root() -> Path:
    return Path(get_settings().product_lines_dir)


def parse_ref(ref: str) -> tuple[str, int | None]:
    name, _, version = ref.partition("@")
    return name, int(version) if version else None


def _front(path: Path) -> tuple[dict[str, Any], str, str]:
    raw = path.read_text()
    meta: dict[str, Any] = {}
    body = raw
    if raw.startswith("---"):
        _, front, body = raw.split("---", 2)
        meta = yaml.safe_load(front) or {}
    return meta, body.strip(), hashlib.sha256(raw.encode()).hexdigest()


@lru_cache
def _skill(path: Path) -> Skill:
    meta, body, sha = _front(path)
    fixtures = sorted(str(p) for p in (path.parent / "fixtures").glob("*.yaml"))
    return Skill(name=meta.get("name", path.parent.name), version=int(meta.get("version", 1)),
                 description=meta.get("description", ""), task=meta.get("task"), tier=meta.get("tier"),
                 tools=meta.get("tools") or [], output_schema=meta.get("output_schema"), instructions=body,
                 path=str(path), scope=path.parents[2].name, sha256=sha, fixtures=fixtures)


@lru_cache
def _prompt(path: Path) -> Prompt:
    meta, body, sha = _front(path)
    return Prompt(name=meta.get("name", path.stem), version=int(meta.get("version", 1)),
                  description=meta.get("description", ""), text=body + "\n", path=str(path),
                  scope=path.parents[1].name, sha256=sha)


def _check(kind: str, name: str, found: int, wanted: int | None) -> None:
    if wanted is not None and wanted != found:
        raise SkillError(f"{kind} {name}@{wanted} pinned but {name}@{found} is on disk")


def get_skill(product_line: str, ref: str) -> Skill:
    name, version = parse_ref(ref)
    for scope in (product_line, "_shared"):
        path = _root() / scope / "skills" / name / "SKILL.md"
        if path.exists():
            skill = _skill(path)
            _check("skill", name, skill.version, version)
            return skill
    raise SkillError(f"no skill {name} for {product_line}")


def get_prompt(product_line: str, ref: str) -> Prompt:
    name, version = parse_ref(ref)
    for scope in (product_line, "_shared"):
        path = _root() / scope / "prompts" / f"{name}.md"
        if path.exists():
            prompt = _prompt(path)
            _check("prompt", name, prompt.version, version)
            return prompt
    raise SkillError(f"no prompt {name} for {product_line}")


def resolve_ref(product_line: str, ref: str) -> Skill | Prompt:
    name, _ = parse_ref(ref)
    for scope in (product_line, "_shared"):
        if (_root() / scope / "skills" / name / "SKILL.md").exists():
            return get_skill(product_line, ref)
    return get_prompt(product_line, ref)


def all_skills() -> list[Skill]:
    return [_skill(p) for p in sorted(_root().glob("*/skills/*/SKILL.md"))]


def all_prompts() -> list[Prompt]:
    return [_prompt(p) for p in sorted(_root().glob("*/prompts/*.md"))]


def output_schema(skill: Skill) -> dict[str, Any] | None:
    if not skill.output_schema:
        return None
    return json.loads((_root() / skill.output_schema).read_text())


def load_fixture(path: str) -> dict[str, Any]:
    return yaml.safe_load(Path(path).read_text())


def registry() -> dict[str, Any]:
    """Serializable index of every skill and prompt, for the rules studio and the evals harness."""
    return {
        "skills": [{"ref": s.ref, "scope": s.scope, "task": s.task, "tier": s.tier, "tools": s.tools,
                    "output_schema": s.output_schema, "fixtures": len(s.fixtures), "sha256": s.sha256,
                    "description": s.description} for s in all_skills()],
        "prompts": [{"ref": p.ref, "scope": p.scope, "sha256": p.sha256} for p in all_prompts()],
    }


def clear_caches() -> None:
    _skill.cache_clear()
    _prompt.cache_clear()
