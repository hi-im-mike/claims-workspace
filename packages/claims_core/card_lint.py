"""Card lint: schema, layering, UX rules (plan section 6.8), widget template and view-model checks.

`lint_all()` is what CI and `python -m claims_core.card_lint` run. Every product line, workflow card,
overlay, mapper, skill and widget template under PRODUCT_LINES_DIR is checked, and each card is also
resolved for every overlay jurisdiction so a narrowing violation in any layer is caught.
"""
from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

import yaml
from pydantic import ValidationError

from . import cards, mappers, skills
from .tools import TOOLS

# The fictional demo cast (data/legacy-seed). Their names may only appear in demo-tenant views.
DEMO_CAST = (
    "Elena Rivera", "Marcus Cole", "Taylor Brooks", "Dana Whitfield", "Coastline Builders", "Priya Raman",
    "Luis Ortega", "Hillsborough Bail Agency", "Grace Okafor", "Jordan Lee", "Avery Chen",
)
PLACEHOLDER = re.compile(r"\b(TODO|TBD|FIXME|XXX|lorem ipsum|placeholder|dummy|test data|sample text)\b", re.I)
CLAIM_ID = re.compile(r"\b[A-Z]{2}-\d{5}\b")
APPROVAL = {a for a, kind in cards.ACTIONS.items() if kind == "approval"}
READ_ONLY = {a for a, kind in cards.ACTIONS.items() if kind == "read"}
MAX_PRIMARY = 2


@dataclass(frozen=True)
class Issue:
    where: str
    code: str
    message: str

    def __str__(self) -> str:
        return f"{self.where}: [{self.code}] {self.message}"


class CardLintError(ValueError):
    def __init__(self, issues: list[Issue]):
        super().__init__("\n".join(str(i) for i in issues))
        self.issues = issues


def _rel(path: Path) -> str:
    try:
        return str(path.relative_to(cards.root()))
    except ValueError:
        return str(path)


def _strings(value: Any) -> Iterable[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for v in value.values():
            yield from _strings(v)
    elif isinstance(value, list):
        for v in value:
            yield from _strings(v)


def content_issues(value: Any, where: str, *, demo_tenant: bool) -> list[Issue]:
    issues = []
    for text in _strings(value):
        if PLACEHOLDER.search(text):
            issues.append(Issue(where, "placeholder", f"placeholder or test content: {text[:60]!r}"))
        if not demo_tenant:
            for name in DEMO_CAST:
                if name.lower() in text.lower():
                    issues.append(Issue(where, "demo_cast", f"demo-cast name {name!r} outside a demo tenant"))
    return issues


def lint_view(view: dict[str, Any], *, demo_tenant: bool, card: cards.ResolvedCard | None = None,
              audience: str | None = None) -> list[Issue]:
    """View-model check (card-ux-lint): no placeholder or demo-cast content outside demo tenants, at most
    two primary actions, only actions the resolved card allows, and no excerpts in summary views."""
    where = f"view:{(view.get('card') or {}).get('card_id', '?')}"
    issues = content_issues(view, where, demo_tenant=demo_tenant)
    audience = audience or view.get("audience", "workbench")
    for mode, keys in ((view.get("card") or {}).get("primary_actions") or {}).items():
        if len(keys) > MAX_PRIMARY:
            issues.append(Issue(where, "primary_actions", f"{mode} has {len(keys)} primary actions (max {MAX_PRIMARY})"))
    if card is not None:
        allowed = set(cards.describe(card, audience)["actions"])
        for action in view.get("actions") or []:
            if action.get("key") not in allowed:
                issues.append(Issue(where, "action_not_allowed", f"{action.get('key')} not in widget.actions for {audience}"))
        aud = card.card.widget.audiences.get(audience)  # type: ignore[call-overload]
        if aud is not None and aud.view == "summary":
            if any("citation" in f for f in view.get("facts") or []) or (view.get("draft") or {}).get("text"):
                issues.append(Issue(where, "summary_excerpts", "summary audience must not carry citations or draft text"))
    for action in view.get("actions") or []:
        if action.get("enabled") is False and not action.get("reason"):
            issues.append(Issue(where, "disabled_without_reason", f"{action.get('key')} is disabled without a reason"))
        if str(action.get("label", "")).strip().lower() in ("ok", "submit", "yes"):
            issues.append(Issue(where, "outcome_label", f"{action.get('key')} needs an outcome label, not {action.get('label')!r}"))
    return issues


def lint_widget_template(path: Path, actions: set[str]) -> list[Issue]:
    where = _rel(path)
    if not path.exists():
        return [Issue(where, "missing", "widget template not found")]
    html = path.read_text()
    checks = [
        (r"<script[^>]*\bsrc\s*=", "external_script", "scripts must be inline"),
        (r"<link[^>]*rel\s*=\s*[\"']?stylesheet", "external_style", "styles must be inline"),
        (r"<(iframe|form|object|embed)\b", "forbidden_element", "no iframes, forms, objects or embeds"),
        (r"\b(fetch|XMLHttpRequest|WebSocket|EventSource|sendBeacon)\s*\(|new\s+(XMLHttpRequest|WebSocket|EventSource)",
         "network", "widgets are network-free; data and actions go through the host bridge"),
        (r"\b(localStorage|sessionStorage|indexedDB|document\.cookie)\b", "storage", "sandboxed widgets have no storage"),
        (r"\beval\s*\(|new\s+Function\s*\(", "dynamic_code", "no eval or new Function"),
        (r"\b100vh\b", "viewport_height", "no 100vh; inline height is content-driven"),
        (r"(src|href)\s*=\s*[\"']https?://", "external_url", "no external resources; icons are inline SVG"),
        (r"@import\s", "css_import", "no CSS imports"),
    ]
    issues = [Issue(where, code, msg) for pattern, code, msg in checks if re.search(pattern, html, re.I)]
    if 'id="root"' not in html:
        issues.append(Issue(where, "root", 'template needs <div id="root">'))
    if "ui/initialize" not in html or "ui/notifications/size-changed" not in html:
        issues.append(Issue(where, "bridge", "template must speak the MCP Apps handshake and report its size"))
    if not re.search(r"role=\"status\"", html):
        issues.append(Issue(where, "announcer", 'template needs one role="status" region'))
    if CLAIM_ID.search(html):
        issues.append(Issue(where, "claim_data", f"claim data in template: {CLAIM_ID.search(html).group(0)}"))  # type: ignore[union-attr]
    issues += content_issues(re.sub(r"<style>.*?</style>", "", html, flags=re.S), where, demo_tenant=False)
    for literal in re.findall(r"callTool\(\s*[\"']([\w.]+)[\"']", html):
        if literal not in actions:
            issues.append(Issue(where, "undeclared_action", f"template calls {literal} which the card does not declare"))
    return issues


def _domain_issues(policy: cards.SecurityPolicy, where: str) -> list[Issue]:
    issues = []
    for key in cards.CSP_KEYS:
        for domain in getattr(policy, key):
            host = domain.removeprefix("https://")
            wildcard_ok = host.startswith("*.") and host.count(".") >= 2 and "*" not in host[2:]
            if not domain.startswith("https://") or ("*" in host and not wildcard_ok):
                issues.append(Issue(where, "security_policy", f"{key} entry {domain!r} must be an https origin, no bare wildcards"))
    return issues


def _subset(child: list[str], parent: list[str], where: str, code: str, what: str) -> list[Issue]:
    extra = sorted(set(child) - set(parent))
    return [Issue(where, code, f"{what} {extra} exceed the parent layer")] if extra else []


def _policy_subset(child: cards.SecurityPolicy, parent: cards.SecurityPolicy, where: str) -> list[Issue]:
    issues = []
    for key in cards.CSP_KEYS:
        issues += _subset(getattr(child, key), getattr(parent, key), where, "security_policy_widened", f"security_policy.{key}")
    return issues


def lint_card(pl: cards.ProductLine, card: cards.WorkflowCard, where: str, *, base: cards.WorkflowCard | None = None) -> list[Issue]:
    issues: list[Issue] = []
    w = card.widget
    ceiling = pl.ceiling
    for role in set(card.roles) | {r for a in w.audiences.values() for r in a.roles} | {r for rs in w.action_roles.values() for r in rs}:
        if role not in cards.ROLES:
            issues.append(Issue(where, "role", f"unknown role {role!r}; use {list(cards.ROLES)}"))
    for cp in card.checkpoints:
        if cp not in cards.CHECKPOINTS:
            issues.append(Issue(where, "checkpoint", f"unknown checkpoint {cp!r}"))
    if card.budget.max_model_calls < sum(1 for s in card.steps if s.kind == "agent"):
        issues.append(Issue(where, "budget", "max_model_calls is below the number of agent steps"))

    seen = set()
    for step in card.steps:
        sw = f"{where}#steps.{step.id}"
        if step.id in seen:
            issues.append(Issue(sw, "duplicate_step", "step ids must be unique"))
        seen.add(step.id)
        for tool in step.tools:
            if tool not in TOOLS:
                issues.append(Issue(sw, "unknown_tool", f"{tool} is not a registered agent tool"))
        issues += _subset(step.tools, ceiling.tools, sw, "tools_exceed_ceiling", "tools")
        if step.kind == "agent":
            if not step.skill or not step.tier:
                issues.append(Issue(sw, "agent_step", "agent steps need a skill and a tier"))
                continue
            try:
                skill = skills.get_skill(pl.id, step.skill)
            except skills.SkillError as exc:
                issues.append(Issue(sw, "skill", str(exc)))
                continue
            issues += _subset(step.tools, skill.tools, sw, "tools_exceed_skill", f"tools (skill {skill.ref} allows {skill.tools})")
        elif step.skill or step.tier or step.tools:
            issues.append(Issue(sw, "code_step", "code steps take no skill, tier or tools"))
        for ref in filter(None, [step.prompt]):
            try:
                skills.get_prompt(pl.id, ref)
            except skills.SkillError as exc:
                issues.append(Issue(sw, "prompt", str(exc)))
    if card.prompt:
        try:
            skills.get_prompt(pl.id, card.prompt)
        except skills.SkillError as exc:
            issues.append(Issue(where, "prompt", str(exc)))

    # widget block: layering ceilings
    for action in w.actions:
        if action not in cards.ACTIONS:
            issues.append(Issue(where, "unknown_action", f"{action} is not in the action catalog"))
    issues += _subset(w.actions, ceiling.actions, where, "actions_exceed_ceiling", "widget.actions")
    issues += _policy_subset(w.security_policy, ceiling.security_policy, where)
    issues += _domain_issues(w.security_policy, where)

    # UX rules (section 6.8)
    for mode, keys in w.primary_actions.items():
        if mode not in w.display_modes:
            issues.append(Issue(where, "primary_actions_mode", f"primary_actions.{mode} is not a display mode"))
        if len(keys) > MAX_PRIMARY:
            issues.append(Issue(where, "primary_actions", f"primary_actions.{mode} has {len(keys)} actions (max {MAX_PRIMARY})"))
        issues += _subset(keys, w.actions, where, "primary_not_in_actions", f"primary_actions.{mode}")
    issues += _subset(w.confirm, w.actions, where, "confirm_not_in_actions", "confirm")
    for action in sorted(set(w.actions) & APPROVAL - set(w.confirm)):
        issues.append(Issue(where, "approval_without_confirm", f"{action} must be listed in widget.confirm"))
    for action in w.action_roles:
        if action not in w.actions:
            issues.append(Issue(where, "action_roles", f"action_roles.{action} is not in widget.actions"))
    if "workbench" not in w.audiences:
        issues.append(Issue(where, "audience", "a workbench audience is required"))
    for name, aud in w.audiences.items():
        if aud.actions is not None:
            issues += _subset(aud.actions, w.actions, where, "audience_actions", f"audiences.{name}.actions")
    teams = w.audiences.get("teams")
    if teams is not None:
        teams_actions = w.actions if teams.actions is None else teams.actions
        writes = sorted(set(teams_actions) - READ_ONLY)
        if writes:
            issues.append(Issue(where, "teams_read_only", f"teams audience is read-only in v1; remove {writes}"))
        if teams.view != "summary":
            issues.append(Issue(where, "teams_summary", "teams audience must use the summary view"))
    issues += content_issues(w.params, f"{where}#widget.params", demo_tenant=False)
    issues += content_issues({"name": card.name, "description": card.description}, where, demo_tenant=False)

    template = cards.asset_path(w.template)
    issues += lint_widget_template(template, set(w.actions))
    schema_path = cards.asset_path(w.view_schema)
    if not schema_path.exists():
        issues.append(Issue(where, "view_schema", f"{w.view_schema} not found"))
    else:
        try:
            json.loads(schema_path.read_text())
        except ValueError as exc:
            issues.append(Issue(where, "view_schema", f"invalid JSON: {exc}"))

    if base is not None:
        bw = base.widget
        issues += _subset(w.actions, bw.actions, where, "overlay_widened_actions", "widget.actions")
        issues += _policy_subset(w.security_policy, bw.security_policy, where)
        for b_step in base.steps:
            step = next((s for s in card.steps if s.id == b_step.id), None)
            if step is not None:
                issues += _subset(step.tools, b_step.tools, f"{where}#steps.{step.id}", "overlay_widened_tools", "tools")
        if card.budget.max_model_calls > base.budget.max_model_calls or card.budget.max_tokens > base.budget.max_tokens:
            issues.append(Issue(where, "overlay_widened_budget", "overlays can only lower the budget"))
    return issues


def lint_overlay(name: str, overlay: cards.Overlay, base: cards.WorkflowCard, where: str) -> list[Issue]:
    issues = []
    a = overlay.applies_to
    if not a.state:
        issues.append(Issue(where, "applies_to", "an overlay needs at least a state"))
    if a.city and not a.county:
        issues.append(Issue(where, "applies_to", "a city overlay needs its county"))
    if "template" in overlay.widget and a.specificity() > 1:
        issues.append(Issue(where, "template_override", "widget.template may be overridden only at product-line or state level"))
    if "view_schema" in overlay.widget and a.specificity() > 1:
        issues.append(Issue(where, "template_override", "widget.view_schema may be overridden only at product-line or state level"))
    known = {s.id for s in base.steps}
    for patch in overlay.steps:
        if patch.get("id") not in known:
            issues.append(Issue(where, "overlay_step", f"overlay cannot add step {patch.get('id')!r}"))
        extra = set(patch) - {"id", "tools", "tier", "skill", "prompt"}
        if extra:
            issues.append(Issue(where, "overlay_step", f"overlay step keys {sorted(extra)} are not overridable"))
    try:
        cards.Widget.model_validate(cards.apply_overlay(base.model_dump(mode="json"), overlay)["widget"])
    except ValidationError as exc:
        issues.append(Issue(where, "schema", str(exc).splitlines()[0]))
    return issues


def lint_mapper(pl_id: str, card: cards.WorkflowCard, where: str) -> list[Issue]:
    issues = []
    path = mappers.mapper_path(pl_id, card.workflow)
    if card.mapper is None:
        return [Issue(where, "mapper", "card names no mapper")] if path.exists() else []
    if not path.exists():
        return [Issue(where, "mapper", f"{_rel(path)} not found")]
    try:
        mapper = mappers.Mapper.model_validate(yaml.safe_load(path.read_text()))
        mappers.lint(mapper)
    except (ValidationError, mappers.MapperError) as exc:
        return [Issue(_rel(path), "mapper", str(exc).splitlines()[0])]
    if f"{mapper.id}@{mapper.version}" != card.mapper:
        issues.append(Issue(where, "mapper_version", f"card pins {card.mapper} but {_rel(path)} is {mapper.id}@{mapper.version}"))
    if mapper.rule_pack != card.rules.pack:
        issues.append(Issue(where, "mapper_rule_pack", f"mapper targets {mapper.rule_pack}, card uses {card.rules.pack}"))
    fact_names = {f.name for f in card.facts}

    def walk(expr: Any) -> Iterable[str]:
        if isinstance(expr, dict):
            if expr.get("from") == "fact":
                yield expr["name"]
            for key in ("first_of", "any_of", "max_date", "min_date"):
                for sub in expr.get(key, []):
                    yield from walk(sub)

    for name, expr in mapper.inputs.items():
        for fact in walk(expr):
            if fact not in fact_names:
                issues.append(Issue(_rel(path), "mapper_fact", f"inputs.{name} reads fact {fact!r} the card does not declare"))
    for c in mapper.conflicts:
        if c.fact not in fact_names:
            issues.append(Issue(_rel(path), "mapper_fact", f"conflict check reads undeclared fact {c.fact!r}"))
    fixtures = sorted((path.parent / "fixtures").glob("*.yaml"))
    if not fixtures:
        issues.append(Issue(_rel(path), "mapper_fixtures", "every mapper needs golden fixtures in fixtures/*.yaml"))
    return issues


def _pack_product_lines() -> dict[str, set[str]]:
    packs: dict[str, set[str]] = {}
    for path in cards.root().glob("*/rules/*.yaml"):
        data = yaml.safe_load(path.read_text()) or {}
        packs.setdefault(data.get("product_line", ""), set()).update(r.get("workflow") for r in data.get("rules", []))
    return packs


def lint_skills() -> list[Issue]:
    issues = []
    for skill in skills.all_skills():
        where = _rel(Path(skill.path))
        if not skill.description:
            issues.append(Issue(where, "skill", "skills need a description"))
        if skill.task is None:
            issues.append(Issue(where, "skill", "skills need a task"))
        for tool in skill.tools:
            if tool not in TOOLS:
                issues.append(Issue(where, "unknown_tool", f"{tool} is not a registered agent tool"))
        if skill.output_schema and not (cards.root() / skill.output_schema).exists():
            issues.append(Issue(where, "output_schema", f"{skill.output_schema} not found"))
        if not skill.fixtures:
            issues.append(Issue(where, "skill_fixtures", "every runtime skill needs eval fixtures in fixtures/*.yaml"))
        issues += content_issues(skill.instructions, where, demo_tenant=False)
    return issues


def lint_all() -> list[Issue]:
    cards.clear_caches()
    issues: list[Issue] = []
    root = cards.root()
    packs = _pack_product_lines()
    for path in sorted(root.glob("*/card.yaml")):
        if path.parent.name.startswith("_"):
            continue
        where = _rel(path)
        try:
            pl = cards.ProductLine.model_validate(yaml.safe_load(path.read_text()))
        except ValidationError as exc:
            issues.append(Issue(where, "schema", str(exc)))
            continue
        if pl.id != path.parent.name:
            issues.append(Issue(where, "id", f"id {pl.id!r} must match the directory name"))
        if pl.default_workflow and pl.default_workflow not in pl.workflows:
            issues.append(Issue(where, "default_workflow", f"{pl.default_workflow} is not in workflows"))
        for pack in pl.rule_packs:
            if not (path.parent / "rules" / f"{pack}.yaml").exists():
                issues.append(Issue(where, "rule_pack", f"rules/{pack}.yaml not found"))
        for tool in pl.ceiling.tools:
            if tool not in TOOLS:
                issues.append(Issue(where, "unknown_tool", f"{tool} is not a registered agent tool"))
        for action in pl.ceiling.actions:
            if action not in cards.ACTIONS:
                issues.append(Issue(where, "unknown_action", f"{action} is not in the action catalog"))
        issues += content_issues({"name": pl.name, "tagline": pl.tagline}, where, demo_tenant=False)
        for wf in pl.workflows:
            cpath = cards.card_dir(pl.id, wf) / "card.yaml"
            cwhere = _rel(cpath)
            if not cpath.exists():
                issues.append(Issue(where, "workflow", f"{cwhere} not found"))
                continue
            try:
                card = cards.WorkflowCard.model_validate(yaml.safe_load(cpath.read_text()))
            except ValidationError as exc:
                issues.append(Issue(cwhere, "schema", str(exc)))
                continue
            if card.id != f"{pl.id}.{wf}" or card.product_line != pl.id or card.workflow != wf:
                issues.append(Issue(cwhere, "id", f"expected id {pl.id}.{wf}, product_line {pl.id}, workflow {wf}"))
            if card.rules.pack != pl.id or wf not in packs.get(card.rules.pack, set()):
                issues.append(Issue(cwhere, "rules", f"no rule pack for {card.rules.pack} has rules for workflow {wf}"))
            issues += lint_card(pl, card, cwhere)
            issues += lint_mapper(pl.id, card, cwhere)
            for opath in sorted((cpath.parent / "overlays").glob("*.yaml")):
                owhere = _rel(opath)
                try:
                    overlay = cards.Overlay.model_validate(yaml.safe_load(opath.read_text()))
                except ValidationError as exc:
                    issues.append(Issue(owhere, "schema", str(exc)))
                    continue
                issues += lint_overlay(opath.stem, overlay, card, owhere)
                try:
                    resolved = cards.resolve(pl.id, wf, overlay.applies_to.model_dump(exclude_none=True))
                except (ValidationError, KeyError, skills.SkillError) as exc:
                    issues.append(Issue(owhere, "resolve", str(exc).splitlines()[0]))
                    continue
                issues += [Issue(owhere, i.code, i.message) for i in lint_card(pl, resolved.card, owhere, base=card)
                           if i.code not in ("missing",)]
            try:
                cards.resolve(pl.id, wf)
            except (KeyError, skills.SkillError, OSError) as exc:
                issues.append(Issue(cwhere, "resolve", str(exc)))
    issues += lint_skills()
    from . import widget_build
    issues += [Issue(_rel(p), "runtime_stale", "inlined card runtime is out of date; run python -m claims_core.widget_build")
               for p in widget_build.build(check=True)]
    seen: set[Issue] = set()
    return [i for i in issues if not (i in seen or seen.add(i))]


def check() -> None:
    issues = lint_all()
    if issues:
        raise CardLintError(issues)


SCHEMA_DIR = "_schema"


def schema_drift() -> list[Issue]:
    issues = []
    for name, schema in cards.json_schemas().items():
        path = cards.root() / SCHEMA_DIR / name
        if not path.exists() or json.loads(path.read_text()) != schema:
            issues.append(Issue(_rel(path), "schema_drift", "regenerate with `python -m claims_core.card_lint schema`"))
    return issues


def write_schemas() -> None:
    (cards.root() / SCHEMA_DIR).mkdir(exist_ok=True)
    for name, schema in cards.json_schemas().items():
        (cards.root() / SCHEMA_DIR / name).write_text(json.dumps(schema, indent=2, ensure_ascii=False) + "\n")


def main(argv: list[str] | None = None) -> int:
    if argv and argv[0] == "schema":
        write_schemas()
        print(f"wrote {SCHEMA_DIR}/*.schema.json")
        return 0
    issues = lint_all() + schema_drift()
    for issue in issues:
        print(issue)
    print(f"{len(issues)} issue(s)" if issues else "cards OK")
    return 1 if issues else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
